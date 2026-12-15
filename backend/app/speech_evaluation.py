import hmac
import json
import re
import unicodedata
import uuid

from app import obd, services
from app.config import settings


def obd_confirmation_token(owner_id: uuid.UUID, recording_id: uuid.UUID, start: int, fragment: str, suffix: str) -> str:
    message = json.dumps(["speech-obd", str(owner_id), str(recording_id), start, fragment, suffix]).encode()
    return hmac.digest(settings.auth_secret.encode(), message, "sha256").hex()


def normalize(text: str) -> str:
    turkish = unicodedata.normalize("NFC", text).translate(str.maketrans("Iİ", "ıi")).lower()
    turkish = re.sub(r"\b\d{1,3}(?:\.\d{3})+\b", lambda match: match.group().replace(".", ""), turkish)
    return " ".join(re.findall(r"[^\W_]+", turkish))


def edit_distance(reference, generated) -> int:
    previous = list(range(len(generated) + 1))
    for row, expected in enumerate(reference, 1):
        current = [row]
        for column, actual in enumerate(generated, 1):
            current.append(min(current[-1] + 1, previous[column] + 1, previous[column - 1] + (expected != actual)))
        previous = current
    return previous[-1]


def compare_symptoms(reference: str, transcript: str) -> dict[str, list[str]]:
    expected = set(services.extract_symptoms(reference))
    actual = set(services.extract_symptoms(transcript))
    return {
        "matched_symptoms": sorted(expected & actual),
        "missing_symptoms": sorted(expected - actual),
        "extra_symptoms": sorted(actual - expected),
    }


def measure(reference: str, transcript: str) -> dict:
    expected_text = normalize(reference)
    actual_text = normalize(transcript)
    expected_words = expected_text.split()
    if not expected_words:
        raise ValueError("Doğrulanmış metin en az bir kelime içermeli")
    expected_chars = expected_text.replace(" ", "")
    actual_chars = actual_text.replace(" ", "")
    word_errors = edit_distance(expected_words, actual_text.split())
    char_errors = edit_distance(expected_chars, actual_chars)
    expected_codes = obd.extract_codes(reference)
    actual_codes = obd.extract_codes(transcript)
    return {
        "word_errors": word_errors,
        "reference_words": len(expected_words),
        "character_errors": char_errors,
        "reference_characters": len(expected_chars),
        "matched_codes": sorted(expected_codes & actual_codes),
        "missing_codes": sorted(expected_codes - actual_codes),
        "extra_codes": sorted(actual_codes - expected_codes),
        "reference_mileage": services.extract_mileage(reference),
        "extracted_mileage": services.extract_mileage(transcript),
        **compare_symptoms(reference, transcript),
    }
