import re
import unicodedata
from datetime import datetime, timedelta
from math import ceil
from statistics import median
from uuid import UUID

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from app import models, schemas

LOOKBACK = timedelta(days=365)
MAX_SAMPLES = 50
COMMON_WORDS = {
    "arac", "aracin", "arabada", "aracta", "bir", "icin", "musteri", "sikayet",
    "servis", "sorun", "sorunu", "var", "yok", "bakim", "tamir", "onarim",
    "degisimi", "degisim", "kontrol", "gerekiyor", "yapilacak", "edilecek",
}


def _terms(*texts: str | None) -> set[str]:
    plain = unicodedata.normalize("NFKD", " ".join(text for text in texts if text).casefold().replace("ı", "i"))
    plain = "".join(character for character in plain if not unicodedata.combining(character))
    return set(re.findall(r"[a-z]{3,}", plain)) - COMMON_WORDS


def _similar(terms: set[str], historical_terms: set[str]) -> bool:
    if not terms or not historical_terms:
        return False
    if terms == historical_terms:
        return True
    common = terms & historical_terms
    return len(common) >= 2 and 2 * len(common) >= len(terms | historical_terms)


def recommend(
    db: Session, owner_id: UUID, payload: schemas.DeliverySuggestionRequest, now: datetime,
) -> schemas.DeliverySuggestion:
    terms = _terms(payload.customer_complaint, payload.symptoms)
    codes = {item.code for item in payload.dtc_codes}
    if not (terms or codes):
        return schemas.DeliverySuggestion(sample_count=0)

    order = models.WorkOrder
    code_match = order.dtc_codes.any(models.DtcCode.code.in_(codes)) if codes else false()
    query = (
        select(order.created_at, order.completed_at, order.customer_complaint, order.symptoms, code_match)
        .join(order.vehicle)
        .where(
            models.Vehicle.owner_id == owner_id,
            order.status == "completed",
            order.created_at >= now - LOOKBACK,
            order.completed_at > order.created_at,
            order.completed_at <= now,
        )
        .order_by(order.completed_at.desc(), order.id)
        .execution_options(yield_per=200)
    )
    durations = []
    with db.execute(query) as rows:
        for started, completed, complaint, symptoms, same_code in rows:
            if same_code or _similar(terms, _terms(complaint, symptoms)):
                elapsed = schemas.to_utc(completed) - schemas.to_utc(started)
                durations.append(elapsed.total_seconds())
                if len(durations) == MAX_SAMPLES:
                    break

    return schemas.DeliverySuggestion(
        sample_count=len(durations),
        median_minutes=ceil(median(durations) / 60) if durations else None,
    )
