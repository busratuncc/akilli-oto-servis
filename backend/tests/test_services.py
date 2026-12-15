from csv import DictReader
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app import main, ml, obd, speech_evaluation
from app.schemas import DtcCodeCreate
from app.services import extract_preview
from test_work_order_review import clients  # noqa: F401


def test_extracts_dtc_and_mileage() -> None:
    preview = extract_preview("Araç 182 bin kilometrede, P0401 ve p0299 kodu verdi.")

    assert preview.dtc_codes == ["P0299", "P0401"]
    assert preview.mileage == 182000
    assert preview.provider == "turkish-rules-v2"
    assert preview.dtc_details[0].description


def test_warns_when_dtc_is_missing() -> None:
    preview = extract_preview("Araç düşük devirde çekişten düşüyor.")

    assert preview.dtc_codes == []
    assert any("OBD-II" in warning for warning in preview.warnings)


def test_extracts_structured_symptoms_actions_and_dotted_mileage() -> None:
    preview = extract_preview(
        "Araç 182.000 km'de. Çekişten düşüyor, siyah duman atıyor. EGR temizlendi."
    )

    assert preview.mileage == 182000
    assert "çekiş düşüklüğü" in preview.probable_fields["symptoms"]
    assert "egzoz dumanı" in preview.probable_fields["symptoms"]
    assert preview.probable_fields["actions"] == ["EGR temizlendi"]


def test_accepts_hexadecimal_obd_codes() -> None:
    assert DtcCodeCreate(code="p0a80").code == "P0A80"

    with pytest.raises(ValidationError):
        DtcCodeCreate(code="X1234")


@pytest.mark.parametrize(("text", "codes"), [
    ("Arıza kodu pe sıfır iki dokuz dokuz.", ["P0299"]),
    ("P,0,2,9,9 ve B-1-2-3-4", ["B1234", "P0299"]),
    ("P0-299, ce sıfır sıfır dört sıfır, u sıfır bir sıfır sıfır", ["C0040", "P0299", "U0100"]),
    ("Arıza kodu PE SIFIR A SEKİZ SIFIR.", ["P0A80"]),
    ("OBD kodu U HARFİ, sıfır, bir, sıfır, sıfır.", ["U0100"]),
    ("Arıza kodu Uşak 0-1-0-0 ve Urfa ili.", ["U0100"]),
    ("Uşak 0100 km uzakta. Urfa 0100.", []),
    ("Arıza kodu 0-2-9-9, kilometre 85000.", []),
    ("P,0,2,9,9,8 ve P 4 2 9 9.", []),
])
def test_recognizes_spelled_obd_codes(text, codes) -> None:
    assert extract_preview(text).dtc_codes == codes


def test_speech_evaluation_accepts_spelled_codes() -> None:
    metrics = speech_evaluation.measure("Arıza kodu P0299", "Arıza kodu pe sıfır iki dokuz dokuz")
    assert metrics["matched_codes"] == ["P0299"]
    assert metrics["missing_codes"] == []


@pytest.mark.parametrize("text", ["0-0-2-9-9 arıza kodu var.", "0.85.000 kilometrede."])
def test_does_not_retry_a_non_code_number(text) -> None:
    assert obd.unresolved_codes(text) == []


def test_retry_includes_the_unrecognized_prefix_in_diagnostic_context() -> None:
    text = "Arıza kodu bey 1-2-3-4."
    candidate, = obd.unresolved_codes(text)
    assert candidate.suffix == "1234"
    assert text[candidate.start:candidate.end] == "bey 1-2-3-4"
    assert obd.extract_codes(text) == set()


@pytest.mark.parametrize(("text", "expected"), [
    ("Cihaz arıza kodu olarak 0, 1, 0, 0 okudu.", "0, 1, 0, 0"),
    ("Arıza kodu bu 0-1-0-0.", "bu 0-1-0-0"),
    ("Arıza kodu o harfi sıfır bir sıfır sıfır.", "o harfi sıfır bir sıfır sıfır"),
    ("Arıza kodu Hu harfi 0-1-0-0.", "Hu harfi 0-1-0-0"),
    ("Bu harfi 0-1-0-0 arıza kodu var.", "Bu harfi 0-1-0-0"),
    ("Harıza kodu sıfır bir sıfır sıfır ilk harf okunmuyor.", "sıfır bir sıfır sıfır"),
])
def test_preserves_the_obd_candidate_for_manual_confirmation(text, expected) -> None:
    candidate, = obd.unresolved_codes(text)
    assert candidate.suffix == "0100"
    assert text[candidate.start:candidate.end] == expected
    assert obd.extract_codes(text) == set()


def test_transcription_response_marks_only_unresolved_codes(clients, monkeypatch) -> None:
    transcript = "🚗 Arıza kodları bu 0-1-0-0 ve 0-4-2-0. Motor arıza kodu P0299."
    monkeypatch.setattr(main.ml, "transcribe_audio", lambda _: ml.TranscriptionResult(
        text=transcript, language="tr", language_probability=1, duration_seconds=4, provider="test",
        obd_audio_ranges={transcript.index("bu 0"): (0.3, 1.5), transcript.index("0-4"): (2.2, 4.1)},
    ))
    client, _ = clients
    response = client.post("/api/audio/transcribe", files={"audio": ("test.wav", b"fixture", "audio/wav")})

    assert response.status_code == 200, response.text
    candidates = response.json()["obd_candidates"]
    assert [{key: value for key, value in item.items() if key != "confirmation_token"} for item in candidates] == [
        {"start": transcript.index("bu 0"), "fragment": "bu 0-1-0-0", "suffix": "0100",
         "audio_range": {"start_seconds": 0.3, "end_seconds": 1.5}},
        {"start": transcript.index("0-4"), "fragment": "0-4-2-0", "suffix": "0420",
         "audio_range": {"start_seconds": 2.2, "end_seconds": 4.0}},
    ]
    assert extract_preview(transcript).dtc_codes == ["P0299"]


def test_saves_original_and_confirmed_obd_codes_for_each_recording_candidate(clients, monkeypatch) -> None:
    client, other_workshop = clients
    transcript = "Arıza kodları bu 0-1-0-0 ve 0-2-9-9."
    monkeypatch.setattr(main.ml, "transcribe_audio", lambda _: ml.TranscriptionResult(
        text=transcript, language="tr", language_probability=1, duration_seconds=4, provider="test",
    ))
    response = client.post("/api/audio/transcribe", files={"audio": ("test.wav", b"fixture", "audio/wav")})
    assert response.status_code == 200, response.text
    recording = response.json()
    path = "/api/speech-evaluations/obd-corrections"
    saved = []
    for candidate, code in zip(recording["obd_candidates"], ("U0100", "P0299"), strict=True):
        data = {
            "recording_id": recording["recording_id"], "candidate_start": candidate["start"],
            "original_fragment": candidate["fragment"], "original_suffix": candidate["suffix"],
            "confirmed_code": code, "confirmation_token": candidate["confirmation_token"],
        }
        assert client.post(path, json={**data, "confirmed_code": "X0100"}).status_code == 422
        assert client.post(path, json={**data, "original_fragment": "Başka metin"}).status_code == 404
        assert other_workshop.post(path, json=data).status_code == 404
        first = client.post(path, json=data)
        assert first.status_code == 200, first.text
        assert client.post(path, json=data).json() == first.json()
        assert client.post(path, json={**data, "confirmed_code": "C0040"}).status_code == 409
        saved.append(first.json())

    assert [(item["original_suffix"], item["confirmed_code"]) for item in saved] == [("0100", "U0100"), ("0299", "P0299")]
    assert client.get(path, params={"recording_id": recording["recording_id"]}).json() == saved
    assert other_workshop.get(path, params={"recording_id": recording["recording_id"]}).json() == []
    assert len(client.get(path).json()) == 2


def test_exports_all_matching_obd_corrections_in_separate_csv_columns(clients) -> None:
    workshop, other = clients
    with main.SessionLocal.begin() as db:
        owner_id = db.scalar(main.select(main.models.User.id).where(main.models.User.email == "shop1@example.com"))
        recording_id, second_recording = uuid4(), uuid4()
        fragments = ['bey, "sıfır" bir sıfır sıfır', "=1+1"]
        fragments += [f"Arıza adayı {index}" for index in range(21)]
        for position, fragment in enumerate(fragments):
            db.add(main.models.SpeechObdCorrection(
                owner_id=owner_id, recording_id=recording_id, candidate_start=position,
                original_fragment=fragment, original_suffix="0100", confirmed_code="U0100",
            ))
        db.add(main.models.SpeechObdCorrection(
            owner_id=owner_id, recording_id=second_recording, candidate_start=0,
            original_fragment="sıfır iki dokuz dokuz", original_suffix="0299", confirmed_code="P0299",
        ))

    path = "/api/speech-evaluations/obd-corrections/export.csv"
    response = workshop.get(path, params={"recording_id": str(recording_id)})
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="obd-duzeltmeleri.csv"'
    assert response.content.startswith(b"\xef\xbb\xbf")
    reader = DictReader(StringIO(response.content.decode("utf-8-sig")))
    assert reader.fieldnames == ["İlk algılanan", "Onaylanan kod"]
    rows = list(reader)
    assert len(rows) == len(fragments)
    assert rows[0] == {"İlk algılanan": fragments[0], "Onaylanan kod": "U0100"}
    assert rows[1] == {"İlk algılanan": "'=1+1", "Onaylanan kod": "U0100"}
    assert rows[-1] == {"İlk algılanan": fragments[-1], "Onaylanan kod": "U0100"}
    all_rows = list(DictReader(StringIO(workshop.get(path).content.decode("utf-8-sig"))))
    assert len(all_rows) == len(fragments) + 1
    assert {"İlk algılanan": "sıfır iki dokuz dokuz", "Onaylanan kod": "P0299"} in all_rows
    assert list(DictReader(StringIO(other.get(path, params={"recording_id": str(recording_id)}).content.decode("utf-8-sig")))) == []


def test_filters_obd_table_and_csv_by_istanbul_confirmation_date_and_code(clients) -> None:
    workshop, other = clients
    recording_id, second_recording = uuid4(), uuid4()
    fixtures = [
        (recording_id, "Önceki gün", "U0100", datetime(2026, 12, 14, 20, 59, tzinfo=timezone.utc)),
        (recording_id, "Günün başlangıcı", "U0100", datetime(2026, 12, 14, 21, tzinfo=timezone.utc)),
        (recording_id, "Farklı onaylanan kod", "P0100", datetime(2026, 12, 15, 11, tzinfo=timezone.utc)),
        (second_recording, "Günün sonu", "U0100", datetime(2026, 12, 15, 20, 59, tzinfo=timezone.utc)),
        (second_recording, "Sonraki gün", "U0100", datetime(2026, 12, 15, 21, tzinfo=timezone.utc)),
    ]
    with main.SessionLocal.begin() as db:
        owner_id = db.scalar(main.select(main.models.User.id).where(main.models.User.email == "shop1@example.com"))
        for position, (recording, fragment, code, created_at) in enumerate(fixtures):
            db.add(main.models.SpeechObdCorrection(
                owner_id=owner_id, recording_id=recording, candidate_start=position,
                original_fragment=fragment, original_suffix="0100", confirmed_code=code, created_at=created_at,
            ))

    list_path = "/api/speech-evaluations/obd-corrections"
    csv_path = f"{list_path}/export.csv"
    for params, expected in [
        (
            {"start_date": "2026-12-15", "end_date": "2026-12-15", "confirmed_code": " u0100 "},
            [("Günün sonu", "U0100"), ("Günün başlangıcı", "U0100")],
        ),
        (
            {"end_date": "2026-12-15", "recording_id": str(recording_id), "confirmed_code": "P0100"},
            [("Farklı onaylanan kod", "P0100")],
        ),
        (
            {"start_date": "2026-12-16"},
            [("Sonraki gün", "U0100")],
        ),
    ]:
        response = workshop.get(list_path, params=params)
        assert response.status_code == 200, response.text
        assert [(row["original_fragment"], row["confirmed_code"]) for row in response.json()] == expected
        response = workshop.get(csv_path, params=params)
        assert response.status_code == 200, response.text
        reader = DictReader(StringIO(response.content.decode("utf-8-sig")))
        assert [(row["İlk algılanan"], row["Onaylanan kod"]) for row in reader] == expected

    assert other.get(list_path, params={"confirmed_code": "U0100"}).json() == []
    other_csv = other.get(csv_path, params={"confirmed_code": "U0100"})
    assert list(DictReader(StringIO(other_csv.content.decode("utf-8-sig")))) == []
    for path in (list_path, csv_path):
        assert workshop.get(path, params={"start_date": "2026-12-16", "end_date": "2026-12-15"}).status_code == 422
        assert workshop.get(path, params={"confirmed_code": "X0100"}).status_code == 422


@pytest.mark.parametrize(("text", "expected"), [
    ("Arıza kodları P0299 ve o,0,1,0,0.", [("0100", "o,0,1,0,0")]),
    ("Arıza kodları 0, 2, 9, 9 ve bu 0, 1, 0, 0.", [("0299", "0, 2, 9, 9"), ("0100", "bu 0, 1, 0, 0")]),
    ("P0299; 0-1-0-0, C0040 ve bu 0-1-0-0.", [("0100", "0-1-0-0"), ("0100", "bu 0-1-0-0")]),
    ("Arıza kodları 0299, 0100, 0420.", [("0299", "0299"), ("0100", "0100"), ("0420", "0420")]),
    ("Arıza kodları P,0,2,9,9, 0,1,0,0.", [("0100", "0,1,0,0")]),
    ("Arıza kodu bu 0100 arıza kodu var.", [("0100", "bu 0100")]),
    ("P0299 ve 1200 km kaldı.", []),
    ("Arıza kodu 0-0-2-9-9. Araç 85.000 kilometrede.", []),
])
def test_multiple_obd_candidates_follow_diagnostic_lists(text, expected) -> None:
    matches = obd.unresolved_codes(text, isolated=True)
    assert [(item.suffix, text[item.start:item.end]) for item in matches] == expected
    assert [item.start for item in matches] == sorted({item.start for item in matches})


def test_code_list_continues_across_whisper_segments(monkeypatch) -> None:
    from faster_whisper import audio

    monkeypatch.setattr(audio, "decode_audio", lambda *_args, **_kwargs: [0] * 80000)
    model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: ([SimpleNamespace(text="U 0 1 0 0")], None))
    first = SimpleNamespace(text="Arıza kodları P,0,2,9,9 ve", start=0, end=2, words=[])
    second = SimpleNamespace(text="bu 0, 1, 0, 0.", start=2, end=4, words=[])
    assert ml._transcript_with_obd_codes(Path("recording.wav"), model, [first, second]) == (
        "Arıza kodları P0299 ve U0100.", {},
    )


def test_audio_ranges_follow_each_candidate_after_normalization(monkeypatch) -> None:
    from faster_whisper import audio

    monkeypatch.setattr(audio, "decode_audio", lambda *_args, **_kwargs: [0] * 160000)
    model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: ([], None))

    def segment(intervals):
        words = [SimpleNamespace(word=word, start=start, end=end) for word, start, end in intervals]
        return SimpleNamespace(text="".join(word.word for word in words), start=words[0].start, end=words[-1].end, words=words)

    first = segment([
        (" Arıza kodları", 0, 0.55), (" P,0,2,9,9", 0.6, 1.3), (" ve", 1.4, 1.55),
        (" bu", 1.7, 1.9), (" 0-1", 2.0, 2.45),
    ])
    second = segment([(" 0-0", 2.5, 3.0), (" ve", 3.1, 3.25), (" bu 0-1-0-0.", 4.0, 5.3)])
    transcript, ranges = ml._transcript_with_obd_codes(Path("recording.wav"), model, [first, second])

    assert transcript == "Arıza kodları P0299 ve bu 0-1 0-0 ve bu 0-1-0-0."
    candidates = obd.unresolved_codes(transcript, isolated=True)
    assert [item.suffix for item in candidates] == ["0100", "0100"]
    assert ranges[candidates[0].start] == pytest.approx((1.58, 3.12))
    assert ranges[candidates[1].start] == pytest.approx((3.88, 5.42))


@pytest.mark.parametrize(("retry_text", "expected"), [
    ("P 0 2 9 9", "P0299"),
    ("P 0 4 2 0", "0-2-9-9"),
    ("P 0 2 9 9 ve B 0 2 9 9", "0-2-9-9"),
    ("sıfır iki dokuz dokuz", "0-2-9-9"),
])
def test_obd_retry_requires_an_unambiguous_prefix_with_the_same_digits(monkeypatch, retry_text, expected) -> None:
    from faster_whisper import audio

    monkeypatch.setattr(audio, "decode_audio", lambda *_args, **_kwargs: [0] * 80000)
    model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: ([SimpleNamespace(text=retry_text)], None))
    words = [SimpleNamespace(word=part, start=index * 0.5, end=(index + 1) * 0.5)
             for index, part in enumerate([" Araç", " sesi,", " 0-2-9-9", " arıza", " kodu", " var."])]
    segment = SimpleNamespace(text="".join(item.word for item in words), start=0, end=3, words=words)

    transcript, _ = ml._transcript_with_obd_codes(Path("recording.wav"), model, [segment])
    assert transcript == f"Araç sesi, {expected} arıza kodu var."


@pytest.mark.parametrize(("text", "expected"), [
    ("Bu 0-1-0-0.", ("0100", True)),
    ("0, 1, 0, 0.", ("0100", False)),
    ("85.000 kilometrede.", None),
    ("0500 lira.", None),
])
def test_isolated_voice_code_candidates(text, expected) -> None:
    candidates = obd.unresolved_codes(text, isolated=True)
    assert [(item.suffix, item.has_unclear_prefix) for item in candidates] == ([expected] if expected else [])


@pytest.mark.parametrize(("prefix", "letter_score", "expected"), [
    ("bu ", True, "U0100"),
    ("bu ", False, "bu 0-1-0-0"),
    ("", True, "0-1-0-0"),
])
def test_obd_retry_can_recover_a_spoken_u_without_guessing_a_missing_letter(monkeypatch, prefix, letter_score, expected) -> None:
    from faster_whisper import audio

    audio_samples = [0] * 64000
    monkeypatch.setattr(audio, "decode_audio", lambda *_args, **_kwargs: audio_samples)
    checked = []

    def score(_model, samples, start, end):
        checked.append((samples is audio_samples, start, end))
        return letter_score

    monkeypatch.setattr(ml, "_sounds_like_standalone_u", score)
    model = SimpleNamespace(transcribe=lambda *_args, **_kwargs: ([SimpleNamespace(text="0-1-0-0")], None))
    parts = [" Arıza", " kodu"] + ([" bu"] if prefix else []) + [" 0-1-0-0."]
    words = [SimpleNamespace(word=part, start=index * 0.2, end=(index + 1) * 0.2)
             for index, part in enumerate(parts)]
    segment = SimpleNamespace(text="".join(item.word for item in words), start=0, end=2, words=words)
    transcript, _ = ml._transcript_with_obd_codes(Path("recording.wav"), model, [segment])
    assert transcript == f"Arıza kodu {expected}."
    assert len(checked) == bool(prefix)
    if checked:
        uses_original_audio, start, end = checked[0]
        assert uses_original_audio and start == pytest.approx(0.4) and end == pytest.approx(0.6)


@pytest.mark.parametrize(("second_margin", "expected"), [(1.2, True), (0.2, False), (float("nan"), False)])
def test_letter_scoring_requires_a_margin_in_two_windows(monkeypatch, second_margin, expected) -> None:
    import numpy as np
    from faster_whisper import tokenizer

    tokens = {word: index for index, word in enumerate(("U", "O", "A", "E", "İ", "P", "B", "C", "Bu", "bu"))}
    monkeypatch.setattr(tokenizer, "Tokenizer", lambda *_args, **_kwargs: SimpleNamespace(
        encode=lambda value: [tokens.get(value.strip(), 77)],
        sot_prev=78, sot_sequence=(79,), no_timestamps=80,
    ))
    scores = iter((1.4, second_margin))
    seen = []

    def generate(_encoded, _prompts, **_options):
        result = np.zeros((2, 10))
        result[0, 0] = next(scores)
        seen.append(result)
        return [SimpleNamespace(logits=[result])]

    def features(_clip):
        return np.zeros((2, 4))

    features.nb_max_frames = 4
    model = SimpleNamespace(
        hf_tokenizer=None, model=SimpleNamespace(is_multilingual=True, generate=generate),
        feature_extractor=features, encode=lambda value: value,
    )
    assert ml._sounds_like_standalone_u(model, np.zeros(16000), 0.2, 0.4) is expected
    assert len(seen) == 2

