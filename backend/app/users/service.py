from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m, notifications as notices
from app.errors import BadRequest, Conflict, NotFound
from app.security import create_access_token, hash_password, verify_password

ROLES = (m.EXECUTOR, m.MANAGER, m.ADMIN)


def user_out(u: m.User) -> dict:
    return {"id": u.id, "login": u.login, "role": u.role, "status": u.status,
            "first_name": u.first_name, "last_name": u.last_name, "middle_name": u.middle_name,
            "department": u.department, "position": u.position}


def login(db: Session, login_: str, password: str) -> str:
    user = db.scalar(select(m.User).where(m.User.login == login_))
    if not user or not verify_password(password, user.password_hash):
        raise BadRequest("Неверный логин или пароль")
    if user.status == m.BLOCKED:
        raise BadRequest("Учётная запись заблокирована")
    return create_access_token(user.id)


def create_user(db: Session, data: dict) -> m.User:
    if data["role"] not in ROLES:
        raise BadRequest("Неизвестная роль")
    if db.scalar(select(m.User).where(m.User.login == data["login"])):
        raise Conflict("Логин уже занят")
    password = data.pop("password")
    user = m.User(password_hash=hash_password(password), **data)
    db.add(user)
    notices.signal(db, db.scalars(select(m.User.id)), "contacts")
    db.commit()
    return user


def get_user(db: Session, user_id: int) -> m.User:
    user = db.get(m.User, user_id)
    if not user:
        raise NotFound("Пользователь не найден")
    return user


def block_user(db: Session, user_id: int) -> m.User:
    user = get_user(db, user_id)
    if user.status == m.BLOCKED:
        return user
    user.status = m.BLOCKED
    user.blocked_at = datetime.now(timezone.utc)
    # Менеджер заблокирован -> его активные проекты переходят «системному менеджеру» (manager_id = NULL)
    if user.role == m.MANAGER:
        for p in db.scalars(select(m.Project).where(m.Project.manager_id == user.id, m.Project.status == m.P_ACTIVE)):
            p.manager_id = None
            if not db.get(m.ProjectMember, (p.id, user.id)):
                notices.revoke_project(db, p, user.id)
    notices.signal(db, db.scalars(select(m.User.id)), "accounts")
    # Назначения исполнителя не меняются: менеджер решает сам
    db.commit()
    return user


def unblock_user(db: Session, user_id: int) -> m.User:
    user = get_user(db, user_id)
    user.status = m.ACTIVE
    user.blocked_at = None
    notices.signal(db, db.scalars(select(m.User.id)), "accounts")
    db.commit()
    return user


def ensure_first_admin(db: Session, login_: str, password: str):
    """Если пользователей ещё нет — создаём первого администратора."""
    if db.scalar(select(m.User.id).limit(1)) is None:
        create_user(db, {"login": login_, "password": password, "role": m.ADMIN,
                         "first_name": "Админ", "last_name": "Системный"})
