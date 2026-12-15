import hashlib
import logging
import math
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from app import obd
from app.config import settings

logger = logging.getLogger(__name__)

EMBEDDING_DIMENSION = 384

_embedding_model = None
_whisper_model = None
_embedding_error: str | None = None
_whisper_error: str | None = None
_embedding_lock = threading.Lock()
_whisper_lock = threading.Lock()
OBD_RETRY_PROMPT = "Arıza kodları harf ve rakamlarla okunur. P 0 1 0 2, B 1 2 3 4, C 0 0 4 0, U 0 1 0 0."
OBD_RETRY_SAMPLE_RATE = 16000
OBD_RETRY_MAX_CLIPS = 8
OBD_RETRY_MAX_SECONDS = 12
OBD_LETTER_PROMPT = "Harfler: U, O, A, E, İ, P, B, C."
OBD_LETTER_MIN_LOGIT_MARGIN = 0.8  # Require this margin in both audio windows.


class TranscriptionUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str
    language_probability: float
    duration_seconds: float
    provider: str


def _cache_directory(name: str) -> Path:
    path = Path(settings.model_cache_dir) / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _get_embedding_model():
    global _embedding_model, _embedding_error
    if _embedding_model is not None:
        return _embedding_model

    with _embedding_lock:
        if _embedding_model is not None:
            return _embedding_model
        try:
            from fastembed import TextEmbedding
            from fastembed.common.model_description import PoolingType, ModelSource

            supported_models = {
                item["model"] for item in TextEmbedding.list_supported_models()
            }
            if settings.embedding_model not in supported_models:
                TextEmbedding.add_custom_model(
                    model=settings.embedding_model,
                    pooling=PoolingType.MEAN,
                    normalization=True,
                    sources=ModelSource(hf=settings.embedding_model),
                    dim=EMBEDDING_DIMENSION,
                    model_file="onnx/model.onnx",
                )

            _embedding_model = TextEmbedding(
                model_name=settings.embedding_model,
                cache_dir=str(_cache_directory("fastembed")),
            )
            _embedding_error = None
        except Exception as exc:  # pragma: no cover - depends on model/network availability
            _embedding_error = str(exc)
            logger.exception("Embedding modeli yüklenemedi; deterministik yedek kullanılacak")
            return None
    return _embedding_model


def _hashing_embedding(text: str) -> list[float]:
    """Offline-safe lexical fallback; it is not presented as a semantic model."""
    vector = [0.0] * EMBEDDING_DIMENSION
    normalized = re.sub(r"\s+", " ", text.casefold()).strip()
    features = re.findall(r"[\wçğıöşü]+", normalized)
    features.extend(
        normalized[index : index + 3]
        for index in range(max(0, len(normalized) - 2))
        if " " not in normalized[index : index + 3]
    )

    for feature in features:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % EMBEDDING_DIMENSION
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[bucket] += sign

    norm = math.sqrt(sum(value * value for value in vector))
    if norm:
        vector = [value / norm for value in vector]
    return vector


def embed_text(text: str, *, kind: str = "passage") -> tuple[list[float], str]:
    prefix = "query" if kind == "query" else "passage"
    prepared = f"{prefix}: {text.strip()}"
    model = _get_embedding_model()
    if model is None:
        return _hashing_embedding(prepared), "hashing-fallback-v1"

    try:
        vector = next(iter(model.embed([prepared])))
        return [float(value) for value in vector], settings.embedding_model
    except Exception as exc:  # pragma: no cover - runtime/model-specific failure
        global _embedding_error
        _embedding_error = str(exc)
        logger.exception("Embedding üretilemedi; deterministik yedek kullanılacak")
        return _hashing_embedding(prepared), "hashing-fallback-v1"


def _get_whisper_model():
    global _whisper_model, _whisper_error
    if _whisper_model is not None:
        return _whisper_model

    with _whisper_lock:
        if _whisper_model is not None:
            return _whisper_model
        try:
            from faster_whisper import WhisperModel

            _whisper_model = WhisperModel(
                settings.whisper_model,
                device=settings.whisper_device,
                compute_type=settings.whisper_compute_type,
                download_root=str(_cache_directory("whisper")),
            )
            _whisper_error = None
        except Exception as exc:  # pragma: no cover - depends on model/network availability
            _whisper_error = str(exc)
            logger.exception("Whisper modeli yüklenemedi")
            raise TranscriptionUnavailableError(
                "Whisper modeli yüklenemedi. Model önbelleğini ve ağ bağlantısını kontrol edin."
            ) from exc
    return _whisper_model


def _obd_clip_bounds(segment, text: str, candidate: obd.UnresolvedCode) -> tuple[float, float, float | None]:
    # Whisper can put an entire sentence in one segment. Locate the digits more precisely.
    words = segment.words or []
    aligned_text = "".join(word.word for word in words)
    if not words or aligned_text.strip() != text:
        return segment.start, segment.end, None
    offset = len(aligned_text) - len(aligned_text.lstrip())
    cursor = 0
    covered = []
    for word in words:
        next_cursor = cursor + len(word.word)
        if cursor < candidate.end + offset and next_cursor > candidate.start + offset:
            covered.append(word)
        cursor = next_cursor
    if not covered:
        return segment.start, segment.end, None
    return covered[0].start, covered[-1].end, covered[0].end


def _sounds_like_standalone_u(model, audio, start: float, end: float) -> bool:
    import numpy as np
    from faster_whisper.audio import pad_or_trim
    from faster_whisper.tokenizer import Tokenizer

    if not 0.07 <= end - start <= 0.45:
        return False
    tokenizer = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe", language="tr")
    prompt = [
        tokenizer.sot_prev, *tokenizer.encode(" " + OBD_LETTER_PROMPT),
        *tokenizer.sot_sequence, tokenizer.no_timestamps,
    ]
    u_token, = tokenizer.encode(" U")
    competing_tokens = [tokenizer.encode(" " + word)[0] for word in ("O", "A", "E", "İ", "P", "B", "C", "Bu", "bu")]
    for padding in (0, 0.03):
        first_sample = max(0, int((start - padding) * OBD_RETRY_SAMPLE_RATE))
        last_sample = int((end + padding) * OBD_RETRY_SAMPLE_RATE)
        # Keep the prefix separate from both the cue and the spoken digits.
        clip = np.pad(audio[first_sample:last_sample], (3200, 4800))
        mel = pad_or_trim(model.feature_extractor(clip), model.feature_extractor.nb_max_frames)
        encoded = model.encode(mel)
        result = model.model.generate(
            encoded, [prompt], beam_size=1, max_length=len(prompt) + 1, return_logits_vocab=True,
        )[0]
        logits = np.asarray(result.logits[0])
        if logits.ndim == 2:
            logits = logits[0]
        if logits.ndim != 1:
            return False
        competitors = logits[competing_tokens]
        margin = logits[u_token] - np.max(competitors)
        if not np.isfinite(margin) or margin < OBD_LETTER_MIN_LOGIT_MARGIN:
            return False
    return True


def _retry_obd_code(model, audio, first, last, candidate, *, lead, tail) -> set[str]:
    start = max(0, int((first - lead) * OBD_RETRY_SAMPLE_RATE))
    end = int((last + tail) * OBD_RETRY_SAMPLE_RATE)
    segments, _ = model.transcribe(
        audio[start:end], language="tr", beam_size=5, vad_filter=False,
        condition_on_previous_text=False, initial_prompt=OBD_RETRY_PROMPT,
    )
    return {code for code in obd.extract_codes(" ".join(item.text for item in segments)) if code[1:] == candidate.suffix}


def _transcript_with_obd_codes(path: Path, model, segments) -> str:
    from faster_whisper.audio import decode_audio

    audio = None
    audio_unavailable = False
    retries = 0
    # Keep one transcript in reading order so a list can continue across a Whisper segment boundary.
    ranges = []
    offset = 0
    for segment in segments:
        original = segment.text.strip()
        if original:
            ranges.append((offset, offset + len(original), segment, original))
            offset += len(original) + 1
    transcript = " ".join(original for _, _, _, original in ranges)
    segment_index = len(ranges) - 1

    for candidate in reversed(obd.unresolved_codes(transcript, isolated=True)):
        if audio_unavailable or retries >= OBD_RETRY_MAX_CLIPS:
            break
        # Each fragment has its own audio window. Cross-segment fragments stay available for review.
        while candidate.start < ranges[segment_index][0]:
            segment_index -= 1
        start, end, segment, original = ranges[segment_index]
        if candidate.end > end:
            continue
        local = obd.UnresolvedCode(
            candidate.start - start, candidate.end - start, candidate.suffix, candidate.has_unclear_prefix,
        )
        first, last, first_word_end = _obd_clip_bounds(segment, original, local)
        if not 0 < last - first <= OBD_RETRY_MAX_SECONDS:
            continue
        retries += 1
        try:
            if audio is None:
                audio = decode_audio(str(path), sampling_rate=OBD_RETRY_SAMPLE_RATE)
            matching = _retry_obd_code(model, audio, first, last, candidate, lead=0.75, tail=0.45)
            if not matching and not candidate.has_unclear_prefix and retries < OBD_RETRY_MAX_CLIPS:
                # If the first word was dropped, give the preceding letter more room and trim the next code.
                matching = _retry_obd_code(model, audio, first, last, candidate, lead=1.15, tail=0.15)
                retries += 1
            if (
                not matching
                and first_word_end is not None
                and candidate.has_unclear_prefix
                and re.match(r"(?:bu|o)\b", original[local.start:local.end], flags=re.IGNORECASE)
                and _sounds_like_standalone_u(model, audio, first, first_word_end)
            ):
                matching.add("U" + candidate.suffix)
            if len(matching) == 1:
                code = matching.pop()
                transcript = transcript[:candidate.start] + code + transcript[candidate.end:]
        except Exception:
            audio_unavailable = audio is None
            logger.warning("Arıza kodu için kısa ses bölümü çözümlenemedi", exc_info=True)
    return obd.normalize_codes(transcript)


def transcribe_audio(path: Path) -> TranscriptionResult:
    model = _get_whisper_model()
    try:
        segments, info = model.transcribe(
            str(path),
            language="tr",
            beam_size=5,
            vad_filter=True,
            word_timestamps=True,
            condition_on_previous_text=False,
        )
        completed_segments = list(segments)
    except Exception as exc:  # pragma: no cover - codec/model-specific failure
        global _whisper_error
        _whisper_error = str(exc)
        raise TranscriptionUnavailableError("Ses dosyası çözümlenemedi.") from exc

    transcript = _transcript_with_obd_codes(path, model, completed_segments)
    duration = float(
        getattr(info, "duration", 0.0)
        or (completed_segments[-1].end if completed_segments else 0.0)
    )
    return TranscriptionResult(
        text=transcript,
        language=str(getattr(info, "language", "tr")),
        language_probability=float(getattr(info, "language_probability", 0.0)),
        duration_seconds=duration,
        provider=f"faster-whisper/{settings.whisper_model}",
    )


def runtime_status() -> dict[str, str | bool | None]:
    return {
        "embedding_model": settings.embedding_model,
        "embedding_loaded": _embedding_model is not None,
        "embedding_error": _embedding_error,
        "whisper_model": settings.whisper_model,
        "whisper_loaded": _whisper_model is not None,
        "whisper_error": _whisper_error,
    }
