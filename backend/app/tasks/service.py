from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.attachments import add_attachments, attachments_by
from app.errors import BadRequest, Conflict, Forbidden, NotFound
from app.projects.service import Access, get_access, require_active, require_manager, require_participant

FINAL = (m.COMPLETED, m.ARCHIVED)
# Ручные переходы, которые делает менеджер (завершение — только через итоговый отчёт)
MANAGER_TRANSITIONS = {
    (m.IN_PROGRESS, m.PAUSED), (m.PAUSED, m.IN_PROGRESS), (m.IN_REVIEW, m.IN_PROGRESS),
    (m.IN_PROGRESS, m.ARCHIVED), (m.PAUSED, m.ARCHIVED), (m.IN_REVIEW, m.ARCHIVED),
}


def get_task(db: Session, user: m.User, task_id: int) -> tuple[m.Task, Access]:
    t = db.get(m.Task, task_id)
    if not t:
        raise NotFound("Задача не найдена")
    a = get_access(db, user, t.project_id)
    require_participant(a)
    return t, a


def assignee_rows(db: Session, task_id: int) -> list[m.TaskAssignee]:
    return list(db.scalars(select(m.TaskAssignee).where(m.TaskAssignee.task_id == task_id).order_by(m.TaskAssignee.user_id)))


def task_out(db: Session, t: m.Task) -> dict:
    return {"id": t.id, "project_id": t.project_id, "name": t.name, "description": t.description, "status": t.status,
            "assignees": [{"user_id": a.user_id, "ready": a.ready_at is not None,
                           "blocked": db.get(m.User, a.user_id).status == m.BLOCKED} for a in assignee_rows(db, t.id)]}


def check_assignees(db: Session, project_id: int, user_ids: list[int]) -> list[int]:
    ids = sorted(set(user_ids))
    if not ids:
        raise BadRequest("У задачи должен быть хотя бы один исполнитель")
    for uid in ids:
        if not db.get(m.ProjectMember, (project_id, uid)):
            raise BadRequest(f"Пользователь {uid} не участник проекта")
        if db.get(m.User, uid).status == m.BLOCKED:
            raise BadRequest(f"Пользователь {uid} заблокирован")
    return ids


def require_open_project(a: Access):
    require_active(a.project)


def require_editable(t: m.Task):
    if t.status in FINAL:
        raise Conflict("Задача завершена или архивирована: только чтение")


def create_task(db: Session, a: Access, name: str, description: str, user_ids: list[int]) -> m.Task:
    require_manager(a)               # при manager_id = NULL никто не пройдёт — создание новых задач недоступно
    require_open_project(a)
    ids = check_assignees(db, a.project.id, user_ids)
    t = m.Task(project_id=a.project.id, name=name, description=description)
    db.add(t)
    db.flush()
    db.add_all(m.TaskAssignee(task_id=t.id, user_id=uid) for uid in ids)
    db.commit()
    return t


def set_assignees(db: Session, t: m.Task, a: Access, user_ids: list[int]):
    require_manager(a)
    require_open_project(a)
    require_editable(t)
    if t.status == m.IN_REVIEW:
        raise Conflict("На проверке состав исполнителей менять нельзя — сначала верните задачу в работу")
    ids = check_assignees(db, t.project_id, user_ids)
    current = {r.user_id: r for r in assignee_rows(db, t.id)}
    for uid, row in current.items():
        if uid not in ids:
            db.delete(row)
    for uid in ids:
        if uid not in current:
            db.add(m.TaskAssignee(task_id=t.id, user_id=uid))
    if set(ids) != set(current):
        for row in current.values():
            row.ready_at = None      # состав изменился — подтверждения сбрасываются
    db.commit()


def set_ready(db: Session, t: m.Task, a: Access, user: m.User, ready: bool):
    require_open_project(a)
    if t.status != m.IN_PROGRESS:
        raise Conflict("Подтверждать готовность можно только в задаче «в работе»")
    row = db.get(m.TaskAssignee, (t.id, user.id))
    if not row:
        raise Forbidden("Вы не назначены исполнителем этой задачи")
    row.ready_at = datetime.now(timezone.utc) if ready else None
    db.flush()
    rows = assignee_rows(db, t.id)
    # последнее подтверждение и переход на проверку — в одной транзакции
    if rows and all(r.ready_at for r in rows):
        t.status = m.IN_REVIEW
    db.commit()


def change_status(db: Session, t: m.Task, a: Access, new_status: str):
    require_manager(a)
    require_open_project(a)
    if (t.status, new_status) not in MANAGER_TRANSITIONS:
        raise Conflict(f"Переход {t.status} → {new_status} недопустим")
    if t.status == m.IN_REVIEW and new_status == m.IN_PROGRESS:
        for r in assignee_rows(db, t.id):
            r.ready_at = None        # возврат на доработку сбрасывает подтверждения
    t.status = new_status
    db.commit()


def complete_task(db: Session, storage, t: m.Task, a: Access, user: m.User, text: str, files) -> dict:
    require_manager(a)
    require_open_project(a)
    if t.status != m.IN_REVIEW:
        raise Conflict("Завершить можно только задачу на проверке")
    if not text.strip():
        raise BadRequest("Текст итогового отчёта обязателен")
    report = m.TaskReport(task_id=t.id, manager_id=user.id, text=text)
    db.add(report)
    db.flush()
    add_attachments(db, storage, m.TaskReportAttachment, {"report_id": report.id}, f"tasks/{t.id}/report", files)
    t.status = m.COMPLETED
    db.commit()
    return report_out(db, storage, report)


def report_out(db: Session, storage, r: m.TaskReport) -> dict:
    att = attachments_by(db, storage, m.TaskReportAttachment, m.TaskReportAttachment.report_id, [r.id])
    return {"id": r.id, "task_id": r.task_id, "manager_id": r.manager_id, "text": r.text, "attachments": att[r.id]}


def get_report(db: Session, storage, t: m.Task) -> dict:
    r = db.scalar(select(m.TaskReport).where(m.TaskReport.task_id == t.id))
    if not r:
        raise NotFound("Итогового отчёта нет")
    return report_out(db, storage, r)


# ---------------- замечания и комментарии ----------------
def require_can_write(db: Session, t: m.Task, a: Access, user: m.User):
    """Писать в доске задачи могут менеджер проекта и назначенные исполнители."""
    require_open_project(a)
    require_editable(t)
    if not (a.is_manager or db.get(m.TaskAssignee, (t.id, user.id))):
        raise Forbidden("Писать в задаче могут только исполнители и менеджер проекта")


def add_note(db: Session, storage, t: m.Task, a: Access, user: m.User, text: str, files) -> dict:
    require_can_write(db, t, a, user)
    if not text.strip() and not files:
        raise BadRequest("Пустое замечание")
    n = m.TaskNote(task_id=t.id, sender_id=user.id, text=text)
    db.add(n)
    db.flush()
    add_attachments(db, storage, m.TaskNoteAttachment, {"note_id": n.id}, f"tasks/{t.id}/notes", files)
    db.commit()    # статусы и подтверждения при добавлении материалов не меняются
    return notes_out(db, storage, [n])[0]


def add_comment(db: Session, storage, user: m.User, note_id: int, text: str, files) -> tuple[dict, int]:
    n = db.get(m.TaskNote, note_id)
    if not n:
        raise NotFound("Замечание не найдено")
    t, a = get_task(db, user, n.task_id)
    require_can_write(db, t, a, user)
    if not text.strip() and not files:
        raise BadRequest("Пустой комментарий")
    c = m.TaskNoteComment(note_id=n.id, sender_id=user.id, text=text)
    db.add(c)
    db.flush()
    n.has_comments = True
    add_attachments(db, storage, m.TaskNoteCommentAttachment, {"comment_id": c.id}, f"tasks/{t.id}/comments", files)
    db.commit()
    return comment_out(db, storage, [c])[0], t.id


def comment_out(db: Session, storage, comments: list[m.TaskNoteComment]) -> list[dict]:
    att = attachments_by(db, storage, m.TaskNoteCommentAttachment, m.TaskNoteCommentAttachment.comment_id, [c.id for c in comments])
    return [{"id": c.id, "note_id": c.note_id, "sender_id": c.sender_id, "text": c.text,
             "created_at": c.created_at.isoformat(), "attachments": att[c.id]} for c in comments]


def notes_out(db: Session, storage, notes: list[m.TaskNote]) -> list[dict]:
    att = attachments_by(db, storage, m.TaskNoteAttachment, m.TaskNoteAttachment.note_id, [n.id for n in notes])
    out = []
    for n in notes:
        comments = db.scalars(select(m.TaskNoteComment).where(m.TaskNoteComment.note_id == n.id).order_by(m.TaskNoteComment.id)).all()
        out.append({"id": n.id, "task_id": n.task_id, "sender_id": n.sender_id, "text": n.text,
                    "created_at": n.created_at.isoformat(), "attachments": att[n.id],
                    "comments": comment_out(db, storage, list(comments))})
    return out


def list_notes(db: Session, storage, t: m.Task) -> list[dict]:
    notes = db.scalars(select(m.TaskNote).where(m.TaskNote.task_id == t.id).order_by(m.TaskNote.id)).all()
    return notes_out(db, storage, list(notes))
