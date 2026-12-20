from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app import realtime
from app.config import settings
from app.db import get_db
from app.deps import authenticated, current_user
from app.users import service

router = APIRouter(tags=["users"])


class LoginIn(BaseModel):
    login: str
    password: str


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else None
    token = service.login(db, body.login, body.password, request.headers.get("user-agent"), ip)
    return {"access_token": token, "token_type": "bearer"}


@router.post("/auth/logout", status_code=204)
def logout(db: Session = Depends(get_db), user: m.User = Depends(authenticated)):
    service.logout(db, user)


@router.post("/auth/change-password")
def change_password(body: PasswordChangeIn, db: Session = Depends(get_db), user: m.User = Depends(authenticated)):
    """Доступно и при обязательной смене пароля, когда остальные функции закрыты."""
    service.change_password(db, user, body.current_password, body.new_password)
    return service.me_out(user)


@router.get("/me")
def me(user: m.User = Depends(authenticated)):
    return service.me_out(user)


@router.get("/realtime/token")
def realtime_token(user: m.User = Depends(current_user)):
    """Токен для подключения клиента к Centrifugo."""
    if not settings.centrifugo_secret or (settings.centrifugo_url and not settings.centrifugo_api_key):
        return {"enabled": False, "token": None}
    return {"token": realtime.connection_token(user.id), "enabled": bool(settings.centrifugo_url)}


@router.get("/users")
def list_users(db: Session = Depends(get_db), _: m.User = Depends(current_user)):
    """Справочник активных пользователей (для чатов и добавления в проекты)."""
    users = db.scalars(select(m.User).where(m.User.status == m.ACTIVE).order_by(m.User.last_name))
    return [service.user_out(u) for u in users]
