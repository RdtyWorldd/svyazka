"""Административный раздел. Каждый запрос проверяет роль администратора на сервере."""
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import audit, models as m, realtime
from app.admin import service
from app.db import get_db
from app.deps import require_role
from app.storage import get_storage
from app.users import service as users

router = APIRouter(prefix="/admin", tags=["admin"])
Admin = Depends(require_role(m.ADMIN))


class UserIn(BaseModel):
    login: str
    password: str
    role: str = m.EXECUTOR
    first_name: str
    last_name: str
    middle_name: str | None = None
    department: str | None = None
    position: str | None = None
    must_change_password: bool = False


class RoleIn(BaseModel):
    role: str


class PasswordResetIn(BaseModel):
    temporary_password: str


class ManagerIn(BaseModel):
    manager_id: int


# ---------------- обзор ----------------
@router.get("/overview")
def overview(db: Session = Depends(get_db), storage=Depends(get_storage), _: m.User = Admin):
    """Текущее состояние системы на момент запроса."""
    return service.overview(db, storage)


@router.get("/stats")
def stats(start: datetime, end: datetime, db: Session = Depends(get_db), _: m.User = Admin):
    """Агрегаты за период [start, end). Только количества, без содержимого."""
    return service.period_stats(db, start, end)


# ---------------- пользователи ----------------
@router.get("/users")
def list_users(db: Session = Depends(get_db), _: m.User = Admin):
    return service.list_users(db)


@router.post("/users", status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db), me: m.User = Admin):
    user = users.create_user(db, body.model_dump(), actor=me)
    return service.user_card(db, user.id)


@router.get("/users/{user_id}")
def user_card(user_id: int, db: Session = Depends(get_db), _: m.User = Admin):
    return service.user_card(db, user_id)


@router.post("/users/{user_id}/block")
def block(user_id: int, db: Session = Depends(get_db), me: m.User = Admin):
    users.block_user(db, user_id, me)
    return service.user_card(db, user_id)


@router.post("/users/{user_id}/unblock")
def unblock(user_id: int, db: Session = Depends(get_db), me: m.User = Admin):
    users.unblock_user(db, user_id, me)
    return service.user_card(db, user_id)


@router.put("/users/{user_id}/role")
def change_role(user_id: int, body: RoleIn, db: Session = Depends(get_db), me: m.User = Admin):
    users.change_role(db, user_id, body.role, me)
    return service.user_card(db, user_id)


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, body: PasswordResetIn, db: Session = Depends(get_db), me: m.User = Admin):
    """Временный пароль задаёт администратор. В ответе пароля нет; при входе пользователь обязан его сменить."""
    users.reset_password(db, user_id, body.temporary_password, me)
    return service.user_card(db, user_id)


@router.get("/users/{user_id}/sessions")
def sessions(user_id: int, db: Session = Depends(get_db), _: m.User = Admin):
    users.get_user(db, user_id)
    return [service.session_out(s) for s in users.active_sessions(db, user_id)]


@router.delete("/users/{user_id}/sessions/{session_id}", status_code=204)
def revoke_session(user_id: int, session_id: int, db: Session = Depends(get_db), me: m.User = Admin):
    users.revoke_session(db, user_id, session_id, me)


@router.delete("/users/{user_id}/sessions")
def revoke_all(user_id: int, db: Session = Depends(get_db), me: m.User = Admin):
    return {"revoked": users.revoke_all_sessions(db, user_id, me)}


# ---------------- проекты ----------------
@router.get("/projects")
def projects(db: Session = Depends(get_db), _: m.User = Admin):
    """Организационные данные проектов: без тем, задач, замечаний, комментариев и вложений."""
    return service.list_projects(db)


@router.put("/projects/{project_id}/manager")
def assign_manager(project_id: int, body: ManagerIn, db: Session = Depends(get_db), me: m.User = Admin):
    return service.set_project_manager(db, project_id, body.manager_id, me)


# ---------------- журнал ----------------
@router.get("/audit")
def audit_log(start: datetime | None = None, end: datetime | None = None, user_id: int | None = None,
              action: str | None = None, category: str | None = None,
              after_id: int | None = None, before_id: int | None = None,
              limit: int = Query(100, ge=1, le=service.MAX_AUDIT_PAGE),
              db: Session = Depends(get_db), _: m.User = Admin):
    return service.audit_page(db, start=start, end=end, user_id=user_id, action=action, category=category,
                              after_id=after_id, before_id=before_id, limit=limit)


@router.get("/audit/actions")
def audit_actions(_: m.User = Admin):
    return {"categories": audit.CATEGORIES, "actions": audit.catalog()}


@router.get("/audit/token")
def audit_token(me: m.User = Admin):
    """Подписка на ленту журнала. Короткий срок токена: после потери роли доступ к каналу быстро закрывается."""
    return {"channel": audit.CHANNEL, "token": realtime.subscription_token(me.id, audit.CHANNEL, ttl=300)}
