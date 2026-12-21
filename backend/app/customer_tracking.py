import uuid

from itsdangerous import BadData, URLSafeTimedSerializer

from app.config import settings

LINK_MAX_AGE = 30 * 24 * 60 * 60


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.auth_secret, salt="work-order-customer-tracking")


def create_url(order_id: uuid.UUID) -> str:
    token = _serializer().dumps(str(order_id))
    return f"{settings.frontend_public_url.rstrip('/')}/service-tracking/{order_id}#token={token}"


def accepts_token(order_id: uuid.UUID, token: str) -> bool:
    try:
        return _serializer().loads(token, max_age=LINK_MAX_AGE) == str(order_id)
    except BadData:
        return False
