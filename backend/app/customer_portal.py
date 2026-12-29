"""Customer accounts and saved access to existing service and offer pages."""

import logging
import secrets
import smtplib
import uuid
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app import auth, customer_tracking, estimate, models, schemas, vehicle_history_pdf
from app.config import settings
from app.database import get_db

router = APIRouter(prefix=f"{settings.api_prefix}/customer")
logger = logging.getLogger(__name__)
COOKIE_NAME = "autoservis_customer_session"
LinkKind = Literal["tracking", "estimate"]


class CustomerCodeRequest(BaseModel):
    email: EmailStr
    language: schemas.Language = "tr"


class CustomerCodeVerification(CustomerCodeRequest):
    code: str = Field(pattern=r"^[0-9]{6}$")


class CustomerProfile(BaseModel):
    email: EmailStr


class SaveLink(schemas.EstimatePublicAccess):
    kind: LinkKind
    resource_id: uuid.UUID


class SavedLink(BaseModel):
    id: uuid.UUID
    kind: LinkKind
    available: bool = False
    vehicle: str | None = None
    vehicle_code: str | None = None
    workshop: str | None = None
    reference: str | None = None
    status: str | None = None


class OpenedLink(BaseModel):
    path: str


def session_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def require_customer(request: Request, db: Session = Depends(get_db)) -> models.CustomerAccount:
    token = request.cookies.get(COOKIE_NAME, "")
    account = db.scalar(
        select(models.CustomerAccount).join(models.CustomerSession).where(
            models.CustomerSession.token_hash == session_digest(token),
            models.CustomerSession.expires_at > datetime.now(timezone.utc),
        )
    ) if token else None
    if account is None:
        raise HTTPException(status_code=401, detail="Müşteri oturumu açmanız gerekiyor")
    return account


@router.post("/auth/request-code", status_code=204)
def request_code(payload: CustomerCodeRequest, db: Session = Depends(get_db)):
    email = auth.normalize_email(str(payload.email))
    auth.lock_challenge_subject(db, email, auth.CUSTOMER_LOGIN_CODE)
    now = datetime.now(timezone.utc)
    try:
        challenge, code = auth._issue_challenge(db, email, payload.language, now, auth.CUSTOMER_LOGIN_CODE)
    except auth.OTPRateLimitError as exc:
        raise HTTPException(status_code=429, headers={"Retry-After": str(exc.retry_after)}) from exc
    try:
        auth._send_otp_email(email, code, payload.language, purpose=auth.CUSTOMER_LOGIN_CODE)
    except (OSError, smtplib.SMTPException) as exc:
        db.delete(challenge)
        db.commit()
        logger.warning("Customer code delivery failed")
        raise HTTPException(status_code=503, detail="Giriş kodu gönderilemedi") from exc


@router.post("/auth/verify", response_model=CustomerProfile)
def verify_code(payload: CustomerCodeVerification, request: Request, response: Response, db: Session = Depends(get_db)):
    email = auth.normalize_email(str(payload.email))
    auth.lock_challenge_subject(db, email, auth.CUSTOMER_LOGIN_CODE)
    now = datetime.now(timezone.utc)
    try:
        auth._consume_challenge(db, email, payload.code, now, auth.CUSTOMER_LOGIN_CODE, lock=True)
    except auth.OTPInvalidError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    account = db.scalar(select(models.CustomerAccount).where(models.CustomerAccount.email == email))
    if account is None:
        account = models.CustomerAccount(email=email)
        db.add(account)
        db.flush()
    old_token = request.cookies.get(COOKIE_NAME, "")
    if old_token:
        db.execute(delete(models.CustomerSession).where(models.CustomerSession.token_hash == session_digest(old_token)))
    db.execute(delete(models.CustomerSession).where(
        models.CustomerSession.account_id == account.id, models.CustomerSession.expires_at <= now,
    ))
    token = secrets.token_urlsafe(48)
    db.add(models.CustomerSession(
        account_id=account.id, token_hash=session_digest(token), expires_at=now + timedelta(days=settings.session_expiry_days),
    ))
    db.commit()
    response.set_cookie(
        COOKIE_NAME, token, max_age=settings.session_expiry_days * 86400,
        httponly=True, secure=settings.auth_cookie_secure, samesite="lax", path=router.prefix,
    )
    return CustomerProfile(email=email)


@router.get("/auth/me", response_model=CustomerProfile)
def profile(account: models.CustomerAccount = Depends(require_customer)):
    return CustomerProfile(email=account.email)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        db.execute(delete(models.CustomerSession).where(models.CustomerSession.token_hash == session_digest(token)))
        db.commit()
    response.delete_cookie(COOKIE_NAME, path=router.prefix, secure=settings.auth_cookie_secure, httponly=True)


def token_cipher() -> Fernet:
    key = sha256(f"customer-portal-links:{settings.auth_secret}".encode()).digest()
    return Fernet(urlsafe_b64encode(key))


def resolve_link(db: Session, kind: str, resource_id: uuid.UUID, token: str):
    if kind == "tracking" and customer_tracking.accepts_token(resource_id, token):
        order = db.scalar(select(models.WorkOrder).options(joinedload(models.WorkOrder.vehicle)).where(models.WorkOrder.id == resource_id))
        if order is not None:
            status = "cancelled" if order.status == "cancelled" else "delivered" if order.delivered_at else order.status
            return order, vehicle_history_pdf.order_code(order.id), "received" if status == "draft" else status
    if kind == "estimate":
        record = db.scalar(select(models.Estimate).options(
            joinedload(models.Estimate.work_order).joinedload(models.WorkOrder.vehicle),
        ).where(
            models.Estimate.id == resource_id, models.Estimate.approval_token_hash == estimate.token_hash(token),
        ))
        if record is not None:
            status = "expired" if record.status == "sent" and estimate.is_expired(record.approval_expires_at) else record.status
            return record.work_order, record.estimate_number, status
    return None


def read_link(db: Session, link: models.CustomerSavedLink) -> SavedLink:
    result = SavedLink(id=link.id, kind=link.kind)
    destination = saved_destination(db, link)
    if destination is None:
        return result
    _, (order, reference, status) = destination
    vehicle = order.vehicle
    name = db.scalar(select(models.User.workshop_name).where(models.User.id == vehicle.owner_id))
    return SavedLink(
        id=link.id, kind=link.kind, available=True, vehicle=f"{vehicle.brand} {vehicle.model}",
        vehicle_code=vehicle.anonymous_code, workshop=name or "Akıllı Oto Servis", reference=reference, status=status,
    )


def saved_destination(db: Session, link: models.CustomerSavedLink):
    try:
        token = token_cipher().decrypt(link.encrypted_token).decode()
    except InvalidToken:
        return None
    resolved = resolve_link(db, link.kind, link.resource_id, token)
    return (token, resolved) if resolved is not None else None


def account_link(db: Session, account: models.CustomerAccount, link_id: uuid.UUID) -> models.CustomerSavedLink:
    link = db.scalar(select(models.CustomerSavedLink).where(
        models.CustomerSavedLink.id == link_id, models.CustomerSavedLink.account_id == account.id,
    ))
    if link is None:
        raise HTTPException(status_code=404, detail="Kayıtlı bağlantı bulunamadı")
    return link


@router.get("/links", response_model=list[SavedLink])
def list_links(account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    links = db.scalars(select(models.CustomerSavedLink).where(
        models.CustomerSavedLink.account_id == account.id,
    ).order_by(models.CustomerSavedLink.created_at.desc(), models.CustomerSavedLink.id))
    return [read_link(db, link) for link in links]


@router.post("/links", response_model=SavedLink)
def save_link(payload: SaveLink, account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    if resolve_link(db, payload.kind, payload.resource_id, payload.token) is None:
        raise HTTPException(status_code=404, detail="Bağlantı geçersiz veya süresi dolmuş")
    query = select(models.CustomerSavedLink).where(
        models.CustomerSavedLink.account_id == account.id, models.CustomerSavedLink.kind == payload.kind,
        models.CustomerSavedLink.resource_id == payload.resource_id,
    )
    encrypted_token = token_cipher().encrypt(payload.token.encode())
    link = db.scalar(query)
    if link is None:
        link = models.CustomerSavedLink(account_id=account.id, kind=payload.kind, resource_id=payload.resource_id)
        db.add(link)
    link.encrypted_token = encrypted_token
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        link = db.scalar(query)
        if link is None:
            raise
        link.encrypted_token = encrypted_token
        db.commit()
    return read_link(db, link)


@router.get("/links/{link_id}/open", response_model=OpenedLink)
def open_link(link_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    link = account_link(db, account, link_id)
    destination = saved_destination(db, link)
    if destination is None:
        raise HTTPException(status_code=404, detail="Bağlantı geçersiz veya süresi dolmuş")
    token, _ = destination
    page = "service-tracking" if link.kind == "tracking" else "estimate-approval"
    return OpenedLink(path=f"/{page}/{link.resource_id}#token={token}")


@router.delete("/links/{link_id}", status_code=204)
def remove_link(link_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    db.delete(account_link(db, account, link_id))
    db.commit()
