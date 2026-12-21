import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, models as m, notifications as notices
from app.attachments import add_attachments, attachments_by
from app.errors import BadRequest, Conflict, Forbidden, NotFound
from app.projects.service import Access, get_access, project_person_out, require_active, require_manager, require_participant

logger = logging.getLogger(__name__)
FINAL = (m.COMPLETED, m.ARCHIVED)
# Ручные переходы, которые делает менеджер (завершение — только через итоговый отчёт)
MANAGER_TRANSITIONS = {
    (m.IN_PROGRESS, m.PAUSED), (m.PAUSED, m.IN_PROGRESS), (m.IN_REVIEW, m.IN_PROGRESS),
    (m.IN_PROGRESS, m.ARCHIVED), (m.PAUSED, m.ARCHIVED), (m.IN_REVIEW, m.ARCHIVED),
}


def get_task(db: Session, user: m.User, task_id: int, *, for_update: bool = False) -> tuple[m.Task, Access]:
    if for_update and db.get_bind().dialect.name == "sqlite":
        # SQLite не поддерживает SELECT FOR UPDATE.
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    t = db.get(m.Task, task_id, with_for_update=for_update)
    if not t:
        raise NotFound("Задача не найдена")
    a = get_access(db, user, t.project_id)
    require_participant(a)
    return t, a


def assignee_rows(db: Session, task_id: int) -> list[m.TaskAssignee]:
    return list(db.scalars(select(m.TaskAssignee).where(m.TaskAssignee.task_id == task_id).order_by(m.TaskAssignee.user_id)))


def task_out(db: Session, t: m.Task) -> dict:
    assignees = []
    for row in assignee_rows(db, t.id):
        person = project_person_out(db.get(m.User, row.user_id))
        assignees.append({"user_id": row.user_id, "name": person["name"],
                          "ready": row.ready_at is not None, "blocked": person["status"] == m.BLOCKED})
    return {"id": t.id, "project_id": t.project_id, "name": t.name, "description": t.description, "status": t.status,
            "assignees": assignees}


def task_details(db: Session, storage, t: m.Task) -> dict:
    files = task_attachments(db, storage, t.id, "description", m.TaskAttachment, m.TaskAttachment.task_id, [t.id])
    return {**task_out(db, t), "attachments": files[t.id]}


def task_attachments(db: Session, storage, task_id: int, kind: str, model, column, ids: list[int]) -> dict:
    path = f"/tasks/{task_id}/attachments/{kind}"
    return attachments_by(db, storage, model, column, ids, content_path=path)


def get_attachment(db: Session, task_id: int, kind: str, attachment_id: int):
    if kind == "description":
        query = select(m.TaskAttachment).where(m.TaskAttachment.id == attachment_id, m.TaskAttachment.task_id == task_id)
    elif kind == "notes":
        query = select(m.TaskNoteAttachment).join(m.TaskNote).where(
            m.TaskNoteAttachment.id == attachment_id, m.TaskNote.task_id == task_id)
    elif kind == "comments":
        query = select(m.TaskNoteCommentAttachment).join(m.TaskNoteComment).join(m.TaskNote).where(
            m.TaskNoteCommentAttachment.id == attachment_id, m.TaskNote.task_id == task_id)
    else:
        query = select(m.TaskReportAttachment).join(m.TaskReport).where(
            m.TaskReportAttachment.id == attachment_id, m.TaskReport.task_id == task_id)
    attachment = db.scalar(query)
    if not attachment:
        raise NotFound("Вложение не найдено")
    return attachment


def commit_with_attachments(db: Session, storage, task_id: int, kind: str, model, fk: dict, files,
                            actor: m.User | None = None, project_id: int | None = None):
    uploaded_keys: list[str] = []
    try:
        add_attachments(db, storage, model, fk, f"tasks/{task_id}/{kind}", files, uploaded_keys=uploaded_keys,
                        actor=actor, project_id=project_id)
        db.commit()
    except Exception:
        db.rollback()
        for key in uploaded_keys:
            try:
                storage.remove(key)
            except Exception:
                logger.exception("Не удалось удалить несохранённое вложение задачи %s", task_id)
        raise


def check_assignees(db: Session, project_id: int, user_ids: list[int], *, current_ids=()) -> list[int]:
    ids = sorted(set(user_ids))
    if not ids:
        raise BadRequest("У задачи должен быть хотя бы один исполнитель")
    for uid in ids:
        if not db.get(m.ProjectMember, (project_id, uid)):
            raise BadRequest(f"Пользователь {uid} не участник проекта")
        user = db.get(m.User, uid)
        if user.status == m.BLOCKED:
            raise BadRequest(f"Пользователь {uid} заблокирован")
        if user.role != m.EXECUTOR and uid not in current_ids:
            raise BadRequest(f"Пользователь {uid} не может быть назначен исполнителем")
    return ids


def require_open_project(a: Access):
    require_active(a.project)


def require_editable(t: m.Task):
    if t.status in FINAL:
        raise Conflict("Задача завершена или архивирована: только чтение")


def create_task(db: Session, a: Access, name: str, description: str, user_ids: list[int], *,
                storage=None, files=(), actor: m.User | None = None) -> m.Task:
    require_manager(a)               # при manager_id = NULL никто не пройдёт — создание новых задач недоступно
    require_open_project(a)
    if not name.strip():
        raise BadRequest("Название задачи обязательно")
    ids = check_assignees(db, a.project.id, user_ids)
    t = m.Task(project_id=a.project.id, name=name, description=description)
    db.add(t)
    db.flush()
    db.add_all(m.TaskAssignee(task_id=t.id, user_id=uid) for uid in ids)
    audit.record(db, "task.created", actor, object_type="task", object_id=t.id, project_id=t.project_id)
    log_assignees(db, "task.assignee_added", actor, t, ids)
    notices.task_event(db, t, a.project.manager_id, "Вам назначена задача", ids)
    commit_with_attachments(db, storage, t.id, "description", m.TaskAttachment, {"task_id": t.id}, files,
                            actor, t.project_id)
    return t


def log_assignees(db: Session, action: str, actor: m.User | None, t: m.Task, user_ids):
    for uid in sorted(user_ids):
        audit.record(db, action, actor, target=db.get(m.User, uid), object_type="task", object_id=t.id,
                     project_id=t.project_id)


def log_status(db: Session, actor: m.User | None, t: m.Task):
    audit.record(db, "task.status_changed", actor, object_type="task", object_id=t.id, project_id=t.project_id,
                 detail=t.status)


def set_assignees(db: Session, t: m.Task, a: Access, user_ids: list[int], actor: m.User | None = None):
    require_manager(a)
    require_open_project(a)
    require_editable(t)
    if t.status == m.IN_REVIEW:
        raise Conflict("На проверке состав исполнителей менять нельзя — сначала верните задачу в работу")
    current = {r.user_id: r for r in assignee_rows(db, t.id)}
    ids = check_assignees(db, t.project_id, user_ids, current_ids=current)
    for uid, row in current.items():
        if uid not in ids:
            db.delete(row)
    for uid in ids:
        if uid not in current:
            db.add(m.TaskAssignee(task_id=t.id, user_id=uid))
    if set(ids) != set(current):
        for row in current.values():
            row.ready_at = None      # состав изменился — подтверждения сбрасываются
        log_assignees(db, "task.assignee_added", actor, t, set(ids) - current.keys())
        log_assignees(db, "task.assignee_removed", actor, t, current.keys() - set(ids))
        notices.task_event(db, t, a.project.manager_id, "Вам назначена задача", set(ids) - current.keys())
        notices.task_event(db, t, a.project.manager_id, "Назначение снято", current.keys() - set(ids))
        notices.task_event(db, t, a.project.manager_id, "Изменены исполнители", current.keys() & set(ids))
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
        log_status(db, user, t)
    title = "Задача на проверке" if t.status == m.IN_REVIEW else (
        "Готовность подтверждена" if ready else "Подтверждение отозвано")
    notices.task_event(db, t, user.id, f"{user.first_name} {user.last_name} · {title}")
    db.commit()


def change_status(db: Session, t: m.Task, a: Access, new_status: str, actor: m.User | None = None):
    require_manager(a)
    require_open_project(a)
    if (t.status, new_status) not in MANAGER_TRANSITIONS:
        raise Conflict(f"Переход {t.status} → {new_status} недопустим")
    if t.status == m.IN_REVIEW and new_status == m.IN_PROGRESS:
        for r in assignee_rows(db, t.id):
            r.ready_at = None        # возврат на доработку сбрасывает подтверждения
    t.status = new_status
    log_status(db, actor, t)
    title = {m.IN_PROGRESS: "Задача в работе", m.PAUSED: "Задача приостановлена", m.ARCHIVED: "Задача в архиве"}
    notices.task_event(db, t, a.project.manager_id, title[new_status])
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
    t.status = m.COMPLETED
    log_status(db, user, t)
    notices.task_event(db, t, user.id, "Задача принята")
    commit_with_attachments(db, storage, t.id, "report", m.TaskReportAttachment, {"report_id": report.id}, files,
                            user, t.project_id)
    return report_out(db, storage, report)


def report_out(db: Session, storage, r: m.TaskReport) -> dict:
    att = task_attachments(db, storage, r.task_id, "report", m.TaskReportAttachment, m.TaskReportAttachment.report_id, [r.id])
    return {"id": r.id, "task_id": r.task_id, "manager_id": r.manager_id,
            "manager_name": project_person_out(db.get(m.User, r.manager_id))["name"],
            "text": r.text, "created_at": r.created_at.isoformat(), "attachments": att[r.id]}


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
    notices.task_event(db, t, user.id, f"{user.first_name} {user.last_name} · Новое замечание")
    commit_with_attachments(db, storage, t.id, "notes", m.TaskNoteAttachment, {"note_id": n.id}, files,
                            user, t.project_id)
    return notes_out(db, storage, t.id, [n])[0]


def add_comment(db: Session, storage, user: m.User, note_id: int, text: str, files) -> tuple[dict, int]:
    n = db.get(m.TaskNote, note_id)
    if not n:
        raise NotFound("Замечание не найдено")
    t, a = get_task(db, user, n.task_id, for_update=True)
    require_can_write(db, t, a, user)
    if not text.strip() and not files:
        raise BadRequest("Пустой комментарий")
    c = m.TaskNoteComment(note_id=n.id, sender_id=user.id, text=text)
    db.add(c)
    db.flush()
    n.has_comments = True
    notices.task_event(db, t, user.id, f"{user.first_name} {user.last_name} · Новый комментарий")
    commit_with_attachments(db, storage, t.id, "comments", m.TaskNoteCommentAttachment, {"comment_id": c.id}, files,
                            user, t.project_id)
    return comments_out(db, storage, t.id, [c])[0], t.id


def comments_out(db: Session, storage, task_id: int, comments: list[m.TaskNoteComment]) -> list[dict]:
    att = task_attachments(db, storage, task_id, "comments", m.TaskNoteCommentAttachment,
                           m.TaskNoteCommentAttachment.comment_id, [c.id for c in comments])
    return [{"id": c.id, "note_id": c.note_id, "sender_id": c.sender_id, "text": c.text,
             "sender_name": project_person_out(db.get(m.User, c.sender_id))["name"],
             "created_at": c.created_at.isoformat(), "attachments": att[c.id]} for c in comments]


def notes_out(db: Session, storage, task_id: int, notes: list[m.TaskNote]) -> list[dict]:
    att = task_attachments(db, storage, task_id, "notes", m.TaskNoteAttachment, m.TaskNoteAttachment.note_id, [n.id for n in notes])
    out = []
    for n in notes:
        comments = db.scalars(select(m.TaskNoteComment).where(m.TaskNoteComment.note_id == n.id).order_by(m.TaskNoteComment.id)).all()
        out.append({"id": n.id, "task_id": n.task_id, "sender_id": n.sender_id, "text": n.text,
                    "sender_name": project_person_out(db.get(m.User, n.sender_id))["name"],
                    "created_at": n.created_at.isoformat(), "attachments": att[n.id],
                    "comments": comments_out(db, storage, task_id, list(comments))})
    return out


def list_notes(db: Session, storage, t: m.Task) -> list[dict]:
    notes = db.scalars(select(m.TaskNote).where(m.TaskNote.task_id == t.id).order_by(m.TaskNote.id)).all()
    return notes_out(db, storage, t.id, list(notes))
