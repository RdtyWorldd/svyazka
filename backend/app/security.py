from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.config import settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=settings.bcrypt_rounds)).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


def session_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)


def create_access_token(user_id: int, session_id: int, expires_at: datetime | None = None) -> str:
    exp = expires_at or session_expiry()
    claims = {"sub": str(user_id), "sid": session_id, "exp": exp}
    return jwt.encode(claims, settings.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> tuple[int, int] | None:
    """Возвращает (user_id, session_id). Токены без идентификатора сессии не принимаются."""
    try:
        claims = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
        return int(claims["sub"]), int(claims["sid"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        return None
