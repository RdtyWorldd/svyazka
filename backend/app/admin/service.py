"""Административный раздел: только организационные данные и агрегаты, без содержимого."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import distinct, func, or_, select
from sqlalchemy.orm import Session

from app import audit, models as m
from app.deps import ONLINE_WINDOW
from app.errors import BadRequest, NotFound
from app.projects.service import assign_manager

log = logging.getLogger("svyazka.admin")
MAX_AUDIT_PAGE = 200


def utc(value: datetime) -> datetime:
    """Граница периода в UTC без часового пояса — так время хранится в таблицах (SQLite и PostgreSQL)."""
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def iso(value: datetime | None) -> str | None:
    return m.as_utc(value).isoformat() if value else None


def check_period(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    start, end = utc(start), utc(end)
    if start >= end:
        raise BadRequest("Начало периода должно быть раньше конца")
    if end - start > timedelta(days=3660):
        raise BadRequest("Слишком длинный период")
    return start, end


# ---------------- обзор ----------------
def online_user_ids(db: Session) -> set[int]:
    at = m.now()
    return set(db.scalars(select(m.UserSession.user_id).distinct().join(m.User, m.User.id == m.UserSession.user_id).where(
        m.User.status == m.ACTIVE, m.UserSession.revoked_at.is_(None), m.UserSession.expires_at > at,
        m.UserSession.last_seen_at >= at - ONLINE_WINDOW)))


def overview(db: Session, storage) -> dict:
    try:
        used = storage.usage()
    except Exception as exc:                  # хранилище может быть недоступно — показываем прочерк
        log.warning("Не удалось получить объём хранилища: %s", exc)
        used = None
    return {
        "as_of": m.now().isoformat(),
        "users_total": db.scalar(select(func.count()).select_from(m.User)),
        "users_online": len(online_user_ids(db)),
        "storage_bytes": used,
        "online_window_minutes": int(ONLINE_WINDOW.total_seconds() // 60),
    }


def count_between(db: Session, column, start: datetime, end: datetime, *where) -> int:
    return db.scalar(select(func.count()).where(column >= start, column < end, *where))


def period_stats(db: Session, start: datetime, end: datetime) -> dict:
    start, end = check_period(start, end)
    active = db.scalar(select(func.count(distinct(m.AuditLog.actor_id))).where(
        m.AuditLog.action == "auth.login", m.AuditLog.created_at >= start, m.AuditLog.created_at < end))
    return {
        "start": iso(start), "end": iso(end),
        "active_users": active,
        "active_users_rule": "Пользователи, выполнившие хотя бы один успешный вход за период",
        "messages_sent": count_between(db, m.Message.created_at, start, end),
        "mails_sent": count_between(db, m.MailMessage.sent_at, start, end, m.MailMessage.status == m.SENT_STATUS),
        "projects_created": count_between(db, m.Project.created_at, start, end),
        "tasks_created": count_between(db, m.Task.created_at, start, end),
    }


# ---------------- пользователи ----------------
def admin_user_out(u: m.User, online: set[int]) -> dict:
    return {
        "id": u.id, "login": u.login, "role": u.role, "status": u.status,
        "first_name": u.first_name, "last_name": u.last_name, "middle_name": u.middle_name,
        "department": u.department, "position": u.position,
        "created_at": iso(u.created_at), "last_login_at": iso(u.last_login_at),
        "blocked_at": iso(u.blocked_at), "online": u.id in online,
        "must_change_password": u.must_change_password,
    }


def list_users(db: Session) -> list[dict]:
    online = online_user_ids(db)
    return [admin_user_out(u, online) for u in db.scalars(select(m.User).order_by(m.User.id))]


def user_card(db: Session, user_id: int) -> dict:
    u = db.get(m.User, user_id)
    if not u:
        raise NotFound("Пользователь не найден")
    member_of = select(m.ProjectMember.project_id).where(m.ProjectMember.user_id == u.id)
    projects = db.scalar(select(func.count()).select_from(m.Project).where(
        or_(m.Project.manager_id == u.id, m.Project.id.in_(member_of))))
    tasks = db.scalar(select(func.count()).select_from(m.TaskAssignee).where(m.TaskAssignee.user_id == u.id))
    return {**admin_user_out(u, online_user_ids(db)), "projects_count": projects, "assigned_tasks_count": tasks}


def session_out(s: m.UserSession) -> dict:
    at = m.now()
    return {"id": s.id, "created_at": iso(s.created_at), "last_seen_at": iso(s.last_seen_at),
            "expires_at": iso(s.expires_at), "user_agent": s.user_agent, "ip": s.ip,
            "online": m.as_utc(s.last_seen_at) >= at - ONLINE_WINDOW}


# ---------------- проекты ----------------
def person(u: m.User | None) -> dict | None:
    if u is None:
        return None
    return {"id": u.id, "login": u.login, "name": f"{u.last_name} {u.first_name}", "role": u.role, "status": u.status}


def admin_project_out(db: Session, p: m.Project) -> dict:
    members = db.scalars(
        select(m.User).join(m.ProjectMember, m.ProjectMember.user_id == m.User.id)
        .where(m.ProjectMember.project_id == p.id).order_by(m.User.last_name, m.User.first_name, m.User.id))
    return {
        "id": p.id, "name": p.name, "status": p.status,
        "manager": person(db.get(m.User, p.manager_id)) if p.manager_id else None,
        "system_manager": p.manager_id is None,
        "members": [person(u) for u in members],
        "created_at": iso(p.created_at), "updated_at": iso(p.updated_at),
    }


def list_projects(db: Session) -> list[dict]:
    return [admin_project_out(db, p) for p in db.scalars(select(m.Project).order_by(m.Project.id))]


def set_project_manager(db: Session, project_id: int, manager_id: int, actor: m.User) -> dict:
    p = db.get(m.Project, project_id)
    if not p:
        raise NotFound("Проект не найден")
    assign_manager(db, p, manager_id, actor)
    return admin_project_out(db, p)


# ---------------- журнал ----------------
def audit_page(db: Session, *, start: datetime | None, end: datetime | None, user_id: int | None,
               action: str | None, category: str | None, after_id: int | None, before_id: int | None,
               limit: int) -> dict:
    limit = max(1, min(limit, MAX_AUDIT_PAGE))
    q = select(m.AuditLog)
    if start is not None:
        q = q.where(m.AuditLog.created_at >= utc(start))
    if end is not None:
        q = q.where(m.AuditLog.created_at < utc(end))
    if start is not None and end is not None and utc(start) >= utc(end):
        raise BadRequest("Начало периода должно быть раньше конца")
    if user_id is not None:
        q = q.where(or_(m.AuditLog.actor_id == user_id, m.AuditLog.target_user_id == user_id))
    if action:
        if action not in audit.ACTIONS:
            raise BadRequest("Неизвестный тип события")
        q = q.where(m.AuditLog.action == action)
    if category:
        if category not in audit.CATEGORIES:
            raise BadRequest("Неизвестная категория событий")
        q = q.where(m.AuditLog.action.like(f"{category}.%"))
    if after_id is not None:
        # Догрузка ленты после паузы или переподключения: по возрастанию, без пропусков
        rows = list(db.scalars(q.where(m.AuditLog.id > after_id).order_by(m.AuditLog.id).limit(limit + 1)))
    else:
        if before_id is not None:
            q = q.where(m.AuditLog.id < before_id)
        rows = list(db.scalars(q.order_by(m.AuditLog.id.desc()).limit(limit + 1)))
    has_more = len(rows) > limit
    return {"items": [audit.entry_out(r) for r in rows[:limit]], "has_more": has_more}

