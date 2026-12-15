from pathlib import Path
from types import SimpleNamespace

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
    transcript = "🚗 Arıza kodu bu 0-1-0-0. Motor arıza kodu P0299."
    monkeypatch.setattr(main.ml, "transcribe_audio", lambda _: ml.TranscriptionResult(
        text=transcript, language="tr", language_probability=1, duration_seconds=4, provider="test",
    ))
    client, _ = clients
    response = client.post("/api/audio/transcribe", files={"audio": ("test.wav", b"fixture", "audio/wav")})

    assert response.status_code == 200, response.text
    assert response.json()["obd_candidates"] == [
        {"start": transcript.index("bu 0"), "fragment": "bu 0-1-0-0", "suffix": "0100"},
    ]
    assert extract_preview(transcript).dtc_codes == ["P0299"]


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

    assert ml._transcript_with_obd_codes(Path("recording.wav"), model, [segment]) == f"Araç sesi, {expected} arıza kodu var."

