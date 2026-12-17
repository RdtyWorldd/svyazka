"""Персональные события. Запись в транзакции предметной операции, публикация после commit."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, event, select, update
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app import models as m, realtime
from app.db import SessionLocal, get_db
from app.deps import current_user
from app.errors import NotFound

router = APIRouter(prefix="/notifications", tags=["notifications"])
N = m.Notification
State = m.DiscussionNoticeState


def signal(db, users, kind="activity"):
    db.info.setdefault("notify", {}).setdefault(kind, set()).update(users)


@event.listens_for(SessionLocal, "after_commit")
def deliver(db):
    for kind, users in db.info.pop("notify", {}).items():
        realtime.broadcast(users, kind)


@event.listens_for(SessionLocal, "after_rollback")
def discard(db):
    db.info.pop("notify", None)


def participants(db, project):
    ids = set(db.scalars(select(m.ProjectMember.user_id).where(m.ProjectMember.project_id == project.id)))
    if project.manager_id:
        ids.add(project.manager_id)
    return ids


def record(db, users, actor, scope, title, path, project_id=None, message_id=None):
    signal(db, users, "chat" if scope.startswith("chat:") else "activity")
    for uid in set(users) - {actor}:
        db.add(N(user_id=uid, scope=scope, title=title, path=path,
                 project_id=project_id, message_id=message_id))


def project_event(db, project, title, recipients=None, actor=None):
    members = participants(db, project)
    signal(db, members)
    record(db, members if recipients is None else recipients, actor, f"project:{project.id}",
           f"{title} · {project.name}", f"/projects/{project.id}", project.id)


def revoke_project(db, project, uid):
    # Сохраняем системную историю, но убираем недоступные переходы и счётчики.
    where = (N.user_id == uid, N.project_id == project.id)
    db.execute(update(N).where(*where).values(path="/projects", is_read=True))
    signal(db, participants(db, project))
    record(db, {uid}, None, "system", f"Доступ к проекту закрыт · {project.name}", "/projects")


def topic(db, project, discussion, actor=None, msg=None):
    title = f"Новая тема · {discussion.name}"
    path = f"/projects/{project.id}/{discussion.id}"
    if discussion.status == m.P_ARCHIVED:
        title = f"Тема в архиве · {discussion.name}"
        path += "?archive=1"
        db.execute(update(N).where(N.scope == f"discussion:{discussion.id}", N.project_id == project.id,
                                   N.path != "/projects").values(path=path))
    if msg:
        title = f"{actor.first_name} {actor.last_name} · {discussion.name}"
    record(db, participants(db, project), actor.id if msg else project.manager_id,
           f"discussion:{discussion.id}", title, path, project.id, msg.id if msg else None)


def task_event(db, task, actor, title, recipients=None):
    project = db.get(m.Project, task.project_id)
    members = participants(db, project)
    signal(db, members)
    if recipients is None:
        recipients = set(db.scalars(select(m.TaskAssignee.user_id).where(m.TaskAssignee.task_id == task.id)))
        recipients.add(project.manager_id)
    record(db, members.intersection(recipients), actor, f"task:{task.id}", f"{title} · {task.name}",
           f"/projects/{project.id}/tasks/{task.id}", project.id)


class Preferences(BaseModel):
    popup: bool = True
    sound: bool = True
    desktop: bool = False
    quiet: bool = False
    muted: list[Annotated[str, Field(pattern=r"^(chat|task|discussion|project):[1-9][0-9]{0,18}$")]] = Field(
        default_factory=list, max_length=500)


def preferences(row):
    if row is None:
        return Preferences()
    return Preferences(popup=row.popup, sound=row.sound, desktop=row.desktop, quiet=row.quiet,
                       muted=row.muted.split())


@router.get("/token")
def token(me: m.User = Depends(current_user)):
    channel = f"user:{me.id}"
    return {"channel": channel, "token": realtime.subscription_token(me.id, channel)}


@router.put("/settings")
def save_settings(body: Preferences, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    row = m.NotificationSettings(user_id=me.id, **body.model_dump(exclude={"muted"}),
                                 muted=" ".join(sorted(set(body.muted))))
    db.merge(row)
    signal(db, {me.id}, "counters")
    db.commit()
    return preferences(row)


def notices_out(db: Session, rows):
    # Для старых записей также берём название по ID, не разбивая текст по разделителям.
    rows = list(rows)
    titles = {}
    for kind, model in (("task", m.Task), ("discussion", m.Discussion)):
        ids = {int(n.scope.split(":")[1]) for n in rows
               if n.scope.startswith(kind + ":") and n.path != "/projects"}
        if ids:
            query = (select(model.id, m.Project.name, model.name)
                     .join(m.Project, m.Project.id == model.project_id).where(model.id.in_(ids)))
            titles.update({f"{kind}:{key}": (project, name) for key, project, name in db.execute(query)})

    result = []
    for n in rows:
        title, description = n.title, None
        if n.scope in titles and n.path != "/projects":
            project, name = titles[n.scope]
            title = f"{project} · {name}"
            description = n.title.removesuffix(f" · {name}")
            if n.message_id is not None:
                description = f"Новое сообщение · {description}"
        result.append({"id": n.id, "scope": n.scope, "project_id": n.project_id, "message_id": n.message_id,
                       "title": title, "description": description, "path": n.path,
                       "is_read": n.is_read, "created_at": n.created_at.isoformat()})
    return result


@router.get("")
def summary(db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    pending = db.execute(select(N, State.notification_id).outerjoin(State)
                         .where(N.user_id == me.id, N.is_read.is_(False)).order_by(N.id.desc()))
    counts, latest, messages = {}, {}, {}
    for n, acknowledged in pending:
        keys = {n.scope}
        latest.setdefault(n.scope, n)
        if n.message_id is None or (n.scope.startswith("discussion:") and acknowledged is None):
            keys.add("system")
        if n.message_id is not None:
            messages.setdefault(n.scope, []).append(n.message_id)
        if n.scope.startswith("chat:"):
            keys.add("chats")
        if n.project_id:
            keys.update(("projects", f"project:{n.project_id}"))
            if n.scope.startswith("task:"):
                keys.add(f"tasks:{n.project_id}")
            if n.path.endswith("?archive=1"):
                keys.add(f"archive:{n.project_id}")
        for key in keys:
            counts[key] = counts.get(key, 0) + 1
    box = m.MailBox
    mail = db.execute(select(m.MailMessage.id, m.MailMessage.subject, box.received_at, box.is_read, box.folder).join(box, box.message_id == m.MailMessage.id)
                      .where(box.user_id == me.id, m.MailMessage.sender_id != me.id)
                      .order_by(box.received_at.desc(), box.message_id.desc()).limit(1)).first()
    return {"counts": counts, "messages": messages, "latest": notices_out(db, latest.values()),
            "mail": {"id": mail.id, "subject": mail.subject, "time": mail.received_at.isoformat(),
                     "unread": not mail.is_read and mail.folder == m.INBOX} if mail else None,
            "settings": preferences(db.get(m.NotificationSettings, me.id))}


@router.get("/history")
def history(before: int | None = None, limit: int = Query(50, ge=1, le=100),
            db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    stmt = (select(N, State.notification_id).outerjoin(State)
            .where(N.user_id == me.id, ~N.scope.startswith("chat:"), State.dismissed.is_not(True)))
    if before is not None:
        stmt = stmt.where(N.id < before)
    rows = db.execute(stmt.order_by(N.id.desc()).limit(limit)).all()
    items = notices_out(db, (n for n, _ in rows))
    for item, (_, acknowledged) in zip(items, rows):
        if acknowledged is not None:
            item["is_read"] = True
    return items


class Read(BaseModel):
    scope: str
    through: int = Field(gt=0)
    messages: list[int] = Field(default_factory=list, max_length=500)


@router.post("/read")
def read(body: Read, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    where = (N.user_id == me.id, N.scope == body.scope, N.id <= body.through, N.is_read.is_(False))
    changed = db.execute(update(N).where(*where, N.message_id.is_(None)).values(is_read=True)).rowcount
    if body.messages:
        # Не списываем пропущенные при прокрутке сообщения под старшей отметкой.
        operation = update(N).values(is_read=True) if body.scope.startswith("discussion:") else delete(N)
        seen = db.scalars(operation.where(*where, N.message_id.in_(body.messages)).returning(N.message_id)).all()
        if seen:
            insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
            pos = m.ReadPosition
            stmt = insert(pos).values(user_id=me.id, scope=body.scope, message_id=max(seen))
            db.execute(stmt.on_conflict_do_update(index_elements=[pos.user_id, pos.scope],
                       set_={"message_id": max(seen)}, where=pos.message_id < max(seen)))
            changed += len(seen)
    if changed:
        signal(db, {me.id}, "counters")
    db.commit()
    return {"changed": changed}


@router.post("/history/read")
def read_all(db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    db.execute(update(N).where(N.user_id == me.id, N.message_id.is_(None), N.is_read.is_(False)).values(is_read=True))
    # «Прочитать все» не отмечает сами сообщения просмотренными.
    pending = select(N.id).where(N.user_id == me.id, N.scope.startswith("discussion:"),
                                 N.message_id.is_not(None), N.is_read.is_(False))
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    db.execute(insert(State).from_select(["notification_id"], pending).on_conflict_do_nothing())
    signal(db, {me.id}, "counters")
    db.commit()
    return {"ok": True}


@router.delete("/history/{notice_id}", status_code=204)
def remove(notice_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    notice = db.scalar(select(N).where(N.user_id == me.id, N.id == notice_id,
                                       ~N.scope.startswith("chat:")).with_for_update())
    if not notice:
        raise NotFound("Уведомление не найдено")
    if notice.message_id is not None and not notice.is_read:
        # Пока сообщение не видно, запись нужна для счётчика темы.
        state = db.get(State, notice.id)
        if state and state.dismissed:
            raise NotFound("Уведомление не найдено")
        db.merge(State(notification_id=notice.id, dismissed=True))
    else:
        db.execute(delete(State).where(State.notification_id == notice.id))
        db.delete(notice)
    signal(db, {me.id}, "counters")
    db.commit()
