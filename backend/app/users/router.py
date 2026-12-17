from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app import realtime
from app.config import settings
from app.db import get_db
from app.deps import current_user, require_role
from app.users import service

router = APIRouter(tags=["users"])


class LoginIn(BaseModel):
    login: str
    password: str


class UserIn(BaseModel):
    login: str
    password: str
    role: str = m.EXECUTOR
    first_name: str
    last_name: str
    middle_name: str | None = None
    department: str | None = None
    position: str | None = None


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    return {"access_token": service.login(db, body.login, body.password), "token_type": "bearer"}


@router.get("/me")
def me(user: m.User = Depends(current_user)):
    return service.user_out(user)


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


# ---- администратор ----
@router.post("/admin/users", status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db), _: m.User = Depends(require_role(m.ADMIN))):
    return service.user_out(service.create_user(db, body.model_dump()))


@router.get("/admin/users")
def list_all_users(db: Session = Depends(get_db), _: m.User = Depends(require_role(m.ADMIN))):
    return [service.user_out(u) for u in db.scalars(select(m.User).order_by(m.User.id))]


@router.post("/admin/users/{user_id}/block")
def block(user_id: int, db: Session = Depends(get_db), _: m.User = Depends(require_role(m.ADMIN))):
    return service.user_out(service.block_user(db, user_id))


@router.post("/admin/users/{user_id}/unblock")
def unblock(user_id: int, db: Session = Depends(get_db), _: m.User = Depends(require_role(m.ADMIN))):
    return service.user_out(service.unblock_user(db, user_id))
