from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit, models as m, notifications as notices
from app.errors import BadRequest, Conflict, NotFound
from app.security import create_access_token, hash_password, session_expiry, verify_password

ROLES = (m.EXECUTOR, m.MANAGER, m.ADMIN)
MIN_PASSWORD = 8


def user_out(u: m.User) -> dict:
    return {"id": u.id, "login": u.login, "role": u.role, "status": u.status,
            "first_name": u.first_name, "last_name": u.last_name, "middle_name": u.middle_name,
            "department": u.department, "position": u.position}


def me_out(u: m.User) -> dict:
    return {**user_out(u), "must_change_password": u.must_change_password}


# ---------------- вход, выход, пароль ----------------
def login(db: Session, login_: str, password: str, user_agent: str | None = None, ip: str | None = None) -> str:
    user = db.scalar(select(m.User).where(m.User.login == login_))
    if not user or not verify_password(password, user.password_hash):
        # Введённый логин не пишем: туда по ошибке могут вставить пароль. Известного пользователя указываем.
        audit.record(db, "auth.login_failed", user)
        db.commit()
        raise BadRequest("Неверный логин или пароль")
    if user.status == m.BLOCKED:
        audit.record(db, "auth.login_failed", user)
        db.commit()
        raise BadRequest("Учётная запись заблокирована")
    at = m.now()
    session = m.UserSession(user_id=user.id, created_at=at, last_seen_at=at, expires_at=session_expiry(),
                            user_agent=(user_agent or "")[:200] or None, ip=ip)
    db.add(session)
    user.last_login_at = at
    db.flush()
    audit.record(db, "auth.login", user)
    db.commit()
    return create_access_token(user.id, session.id, session.expires_at)


def logout(db: Session, user: m.User):
    session = db.get(m.UserSession, user.session_id)
    if session and session.revoked_at is None:
        session.revoked_at, session.revoke_reason = m.now(), "logout"
        audit.record(db, "auth.logout", user)
        db.commit()


def check_new_password(password: str):
    if len(password) < MIN_PASSWORD:
        raise BadRequest(f"Пароль должен содержать не менее {MIN_PASSWORD} символов")


def change_password(db: Session, user: m.User, current: str, new: str):
    if not verify_password(current, user.password_hash):
        raise BadRequest("Текущий пароль указан неверно")
    check_new_password(new)
    if verify_password(new, user.password_hash):
        raise BadRequest("Новый пароль должен отличаться от текущего")
    user.password_hash = hash_password(new)
    user.must_change_password = False
    audit.record(db, "auth.password_changed", user)
    db.commit()


def revoke_sessions(db: Session, user_id: int, reason: str, actor: m.User | None = None) -> int:
    """Завершает все действующие сессии пользователя. Коммит делает вызывающий."""
    at = m.now()
    sessions = db.scalars(select(m.UserSession).where(
        m.UserSession.user_id == user_id, m.UserSession.revoked_at.is_(None), m.UserSession.expires_at > at)).all()
    target = db.get(m.User, user_id)
    for s in sessions:
        s.revoked_at, s.revoke_reason = at, reason
        if actor is not None:
            audit.record(db, "admin.session_revoked", actor, target=target, object_type="session", object_id=s.id)
    return len(sessions)


# ---------------- администрирование учётных записей ----------------
def create_user(db: Session, data: dict, actor: m.User | None = None) -> m.User:
    if data["role"] not in ROLES:
        raise BadRequest("Неизвестная роль")
    data["login"] = data["login"].strip()
    if not data["login"]:
        raise BadRequest("Логин обязателен")
    if db.scalar(select(m.User).where(m.User.login == data["login"])):
        raise Conflict("Логин уже занят")
    password = data.pop("password")
    user = m.User(password_hash=hash_password(password), **data)
    db.add(user)
    db.flush()
    audit.record(db, "admin.user_created", actor, target=user, detail=user.role)
    notices.signal(db, db.scalars(select(m.User.id)), "contacts")
    db.commit()
    return user


def get_user(db: Session, user_id: int) -> m.User:
    user = db.get(m.User, user_id)
    if not user:
        raise NotFound("Пользователь не найден")
    return user


def forbid_self(actor: m.User | None, user: m.User, action: str):
    if actor is not None and actor.id == user.id:
        raise Conflict(f"Нельзя {action} собственную учётную запись")


def active_admins(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(m.User).where(m.User.role == m.ADMIN, m.User.status == m.ACTIVE))


def transfer_projects(db: Session, user: m.User, actor: m.User | None):
    """Активные проекты менеджера переходят «системному менеджеру» (manager_id = NULL)."""
    for p in db.scalars(select(m.Project).where(m.Project.manager_id == user.id, m.Project.status == m.P_ACTIVE)):
        p.manager_id = None
        if not db.get(m.ProjectMember, (p.id, user.id)):
            notices.revoke_project(db, p, user.id)
        audit.record(db, "project.manager_replaced", actor, project_id=p.id, detail="system")


def block_user(db: Session, user_id: int, actor: m.User | None = None) -> m.User:
    user = get_user(db, user_id)
    forbid_self(actor, user, "заблокировать")
    if user.status == m.BLOCKED:
        return user
    if user.role == m.ADMIN and active_admins(db) <= 1:
        raise Conflict("Нельзя заблокировать последнего администратора")
    user.status = m.BLOCKED
    user.blocked_at = m.now()
    audit.record(db, "admin.user_blocked", actor, target=user)
    if user.role == m.MANAGER:
        transfer_projects(db, user, actor)
    # Сессии не удаляются: каждый запрос заблокированного отклоняется проверкой статуса (403),
    # а после разблокировки доступ восстанавливается. Принудительно завершить сессии можно отдельно.
    notices.signal(db, db.scalars(select(m.User.id)), "accounts")
    # Назначения исполнителя не меняются: менеджер решает сам
    db.commit()
    return user


def unblock_user(db: Session, user_id: int, actor: m.User | None = None) -> m.User:
    """Восстанавливает доступ. Руководство проектами автоматически не возвращается."""
    user = get_user(db, user_id)
    if user.status == m.ACTIVE:
        return user
    user.status = m.ACTIVE
    user.blocked_at = None
    audit.record(db, "admin.user_unblocked", actor, target=user)
    notices.signal(db, db.scalars(select(m.User.id)), "accounts")
    db.commit()
    return user


def change_role(db: Session, user_id: int, role: str, actor: m.User) -> m.User:
    user = get_user(db, user_id)
    if role not in ROLES:
        raise BadRequest("Неизвестная роль")
    forbid_self(actor, user, "менять роль у")
    if user.role == role:
        return user
    if role == m.ADMIN:
        # Администратор не может быть участником или руководителем проекта: иначе он увидит содержимое.
        member = db.scalar(select(m.ProjectMember.project_id).where(m.ProjectMember.user_id == user.id).limit(1))
        managed = db.scalar(select(m.Project.id).where(m.Project.manager_id == user.id).limit(1))
        if member is not None or managed is not None:
            raise Conflict("Пользователь состоит в проектах. Сначала исключите его из проектов и замените руководителя")
    if user.role == m.MANAGER:
        transfer_projects(db, user, actor)
    user.role = role
    audit.record(db, "admin.role_changed", actor, target=user, detail=role)
    notices.signal(db, db.scalars(select(m.User.id)), "accounts")
    db.commit()
    return user


def reset_password(db: Session, user_id: int, temporary: str, actor: m.User) -> m.User:
    user = get_user(db, user_id)
    forbid_self(actor, user, "сбросить пароль у")
    check_new_password(temporary)
    user.password_hash = hash_password(temporary)
    user.must_change_password = True
    audit.record(db, "admin.password_reset", actor, target=user)
    revoke_sessions(db, user.id, "password")
    db.commit()
    return user


def active_sessions(db: Session, user_id: int) -> list[m.UserSession]:
    return list(db.scalars(select(m.UserSession).where(
        m.UserSession.user_id == user_id, m.UserSession.revoked_at.is_(None),
        m.UserSession.expires_at > m.now()).order_by(m.UserSession.last_seen_at.desc())))


def revoke_session(db: Session, user_id: int, session_id: int, actor: m.User):
    s = db.get(m.UserSession, session_id)
    if not s or s.user_id != user_id or s.revoked_at is not None or m.as_utc(s.expires_at) <= m.now():
        raise NotFound("Активная сессия не найдена")
    s.revoked_at, s.revoke_reason = m.now(), "admin"
    audit.record(db, "admin.session_revoked", actor, target=get_user(db, user_id), object_type="session", object_id=s.id)
    db.commit()


def revoke_all_sessions(db: Session, user_id: int, actor: m.User) -> int:
    get_user(db, user_id)
    count = revoke_sessions(db, user_id, "admin", actor)
    db.commit()
    return count


def ensure_first_admin(db: Session, login_: str, password: str):
    """Если пользователей ещё нет — создаём первого администратора."""
    if db.scalar(select(m.User.id).limit(1)) is None:
        create_user(db, {"login": login_, "password": password, "role": m.ADMIN,
                         "first_name": "Админ", "last_name": "Системный"})

