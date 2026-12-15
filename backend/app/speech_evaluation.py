import csv
import hmac
import io
import json
import re
import unicodedata
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, obd, services
from app.config import settings
from app.csv_export import csv_cell
from app.date_range import DateRange


def obd_confirmation_token(owner_id: uuid.UUID, recording_id: uuid.UUID, start: int, fragment: str, suffix: str) -> str:
    message = json.dumps(["speech-obd", str(owner_id), str(recording_id), start, fragment, suffix]).encode()
    return hmac.digest(settings.auth_secret.encode(), message, "sha256").hex()


@dataclass(frozen=True)
class ObdCorrectionFilters:
    recording_id: uuid.UUID | None
    date_range: DateRange
    confirmed_code: str | None

    def query(self, owner_id: uuid.UUID):
        model = models.SpeechObdCorrection
        query = select(model).where(model.owner_id == owner_id, *self.date_range.conditions(model.created_at))
        if self.confirmed_code:
            query = query.where(model.confirmed_code == self.confirmed_code)
        if self.recording_id is not None:
            return query.where(model.recording_id == self.recording_id).order_by(model.candidate_start)
        return query.order_by(model.created_at.desc(), model.id.desc())


def obd_corrections_csv(db: Session, owner_id: uuid.UUID, filters: ObdCorrectionFilters):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("İlk algılanan", "Onaylanan kod"))
    yield "\ufeff" + output.getvalue()

    model = models.SpeechObdCorrection
    query = filters.query(owner_id).with_only_columns(model.original_fragment, model.confirmed_code)
    for batch in db.execute(query.execution_options(yield_per=500)).partitions():
        output.seek(0)
        output.truncate(0)
        writer.writerows((csv_cell(fragment), code) for fragment, code in batch)
        yield output.getvalue()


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
