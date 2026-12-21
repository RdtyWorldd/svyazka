from datetime import timedelta

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app import models as m
from app.db import get_db
from app.errors import Forbidden
from app.security import decode_access_token

bearer = HTTPBearer(auto_error=False)
# Отметка активности пишется не чаще раза в минуту, онлайн — активность за последние 3 минуты.
SEEN_THROTTLE = timedelta(minutes=1)
ONLINE_WINDOW = timedelta(minutes=3)
PASSWORD_CHANGE_REQUIRED = "Требуется сменить пароль"


def session_is_active(s: m.UserSession, at) -> bool:
    return s.revoked_at is None and m.as_utc(s.expires_at) > at


def authenticated(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                  db: Session = Depends(get_db)) -> m.User:
    """Пользователь по токену и действующей сессии. Не проверяет обязательную смену пароля."""
    claims = decode_access_token(creds.credentials) if creds else None
    session = db.get(m.UserSession, claims[1]) if claims else None
    at = m.now()
    if session is None or session.user_id != claims[0] or not session_is_active(session, at):
        raise HTTPException(401, "Нужна авторизация")
    user = db.get(m.User, session.user_id)
    if user is None:
        raise HTTPException(401, "Нужна авторизация")
    if user.status == m.BLOCKED:
        raise Forbidden("Учётная запись заблокирована")
    if at - m.as_utc(session.last_seen_at) > SEEN_THROTTLE:
        session.last_seen_at = at
        db.commit()
    user.session_id = session.id          # не колонка: идентификатор текущей сессии для выхода
    return user


def current_user(user: m.User = Depends(authenticated)) -> m.User:
    """Обычная проверка для всех функций: после сброса пароля доступ закрыт до его смены."""
    if user.must_change_password:
        raise Forbidden(PASSWORD_CHANGE_REQUIRED)
    return user


def require_role(*roles: str):
    def checker(user: m.User = Depends(current_user)) -> m.User:
        if user.role not in roles:
            raise Forbidden("Недостаточно прав")
        return user
    return checker
