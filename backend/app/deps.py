from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app import models as m
from app.db import get_db
from app.errors import Forbidden
from app.security import decode_access_token

bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> m.User:
    user_id = decode_access_token(creds.credentials) if creds else None
    user = db.get(m.User, user_id) if user_id else None
    if user is None:
        from fastapi import HTTPException
        raise HTTPException(401, "Нужна авторизация")
    # Токен заблокированного пользователя перестаёт работать сразу (простая замена отзыва сессий)
    if user.status == m.BLOCKED:
        raise Forbidden("Учётная запись заблокирована")
    return user


def require_role(*roles: str):
    def checker(user: m.User = Depends(current_user)) -> m.User:
        if user.role not in roles:
            raise Forbidden("Недостаточно прав")
        return user
    return checker
