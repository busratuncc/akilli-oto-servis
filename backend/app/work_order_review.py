import csv
import io
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, schemas


def draft_fields(extracted: dict) -> schemas.WorkOrderReviewFields:
    if "review_fields" in extracted:
        return schemas.WorkOrderReviewFields.model_validate(extracted["review_fields"])
    fields = extracted.get("probable_fields") or {}
    return schemas.WorkOrderReviewFields(
        mileage=extracted.get("mileage"),
        dtc_codes=sorted(set(extracted.get("dtc_codes") or [])),
        symptoms=", ".join(fields.get("symptoms") or []) or None,
        diagnosis=fields.get("diagnosis"),
        actions=". ".join(fields.get("actions") or []) or None,
        result=fields.get("result"),
    )


def order_fields(order: models.WorkOrder) -> schemas.WorkOrderReviewFields:
    return schemas.WorkOrderReviewFields(
        mileage=order.mileage,
        dtc_codes=sorted({item.code for item in order.dtc_codes}),
        symptoms=(order.symptoms or "").strip() or None,
        diagnosis=(order.diagnosis or "").strip() or None,
        actions=(order.actions or "").strip() or None,
        result=(order.result or "").strip() or None,
    )


def first_extraction(db: Session, order_id: uuid.UUID) -> models.AIExtraction | None:
    return db.scalar(
        select(models.AIExtraction)
        .where(models.AIExtraction.work_order_id == order_id)
        .order_by(models.AIExtraction.created_at, models.AIExtraction.id)
        .limit(1)
    )


def capture_manual_draft(
    db: Session, order: models.WorkOrder, previous: schemas.WorkOrderReviewFields
) -> models.AIExtraction:
    draft = models.AIExtraction(
        work_order_id=order.id,
        provider="manual-entry",
        raw_text="",
        extracted_json={"review_fields": previous.model_dump()},
    )
    db.add(draft)
    db.flush()
    return draft


def revision_query(extraction_id: uuid.UUID):
    return (
        select(models.WorkOrderReview)
        .where(models.WorkOrderReview.extraction_id == extraction_id)
        .order_by(models.WorkOrderReview.created_at.desc(), models.WorkOrderReview.id.desc())
    )


def record_approval(
    db: Session, order: models.WorkOrder, extraction: models.AIExtraction, reviewer_id: uuid.UUID
) -> None:
    snapshot = order_fields(order).model_dump()
    last = db.scalar(revision_query(extraction.id).limit(1))
    if last is None or last.verified_fields != snapshot:
        db.add(models.WorkOrderReview(
            extraction_id=extraction.id,
            reviewer_id=reviewer_id,
            verified_fields=snapshot,
        ))
    extraction.confirmed = True


def csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(value)
    text = str(value)
    # Free-text values are data even when opened in a spreadsheet.
    if text.startswith(("\t", "\r", "\n")) or text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def export_reviews(db: Session, user_id: uuid.UUID) -> str:
    rows = db.execute(
        select(models.WorkOrderReview, models.AIExtraction, models.WorkOrder.id, models.Vehicle.anonymous_code)
        .join(models.AIExtraction, models.AIExtraction.id == models.WorkOrderReview.extraction_id)
        .join(models.WorkOrder, models.WorkOrder.id == models.AIExtraction.work_order_id)
        .join(models.Vehicle, models.Vehicle.id == models.WorkOrder.vehicle_id)
        .where(models.Vehicle.owner_id == user_id)
        .order_by(models.WorkOrderReview.created_at, models.WorkOrderReview.id)
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "review_id", "work_order", "vehicle_code", "reviewed_at_utc", "provider", "field", "draft", "verified", "changed",
    ])
    for revision, extraction, order_id, vehicle_code in rows:
        before = draft_fields(extraction.extracted_json).model_dump()
        for field, original in before.items():
            verified = revision.verified_fields.get(field)
            writer.writerow([
                revision.id, f"SE-{order_id.hex[:6].upper()}", csv_cell(vehicle_code),
                revision.created_at.isoformat(), csv_cell(extraction.provider), field,
                csv_cell(original), csv_cell(verified), int(original != verified),
            ])
    return "\ufeff" + output.getvalue()
