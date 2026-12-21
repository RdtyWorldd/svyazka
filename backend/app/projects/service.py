from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, models as m, notifications as notices
from app.attachments import add_attachments, attachment_out, attachments_by
from app.errors import BadRequest, Conflict, Forbidden, NotFound


class Access:
    """Результат проверки доступа пользователя к проекту."""
    def __init__(self, project: m.Project, is_manager: bool, is_member: bool):
        self.project, self.is_manager, self.is_member = project, is_manager, is_member

    @property
    def participant(self) -> bool:
        return self.is_manager or self.is_member


def get_access(db: Session, user: m.User, project_id: int) -> Access:
    project = db.get(m.Project, project_id)
    if not project:
        raise NotFound("Проект не найден")
    is_manager = project.manager_id == user.id
    is_member = db.get(m.ProjectMember, (project_id, user.id)) is not None
    # Администратор видит только организационные данные, поэтому здесь он не участник.
    # Чужие проекты обычному пользователю не раскрываем.
    if not (is_manager or is_member) and user.role != m.ADMIN:
        raise NotFound("Проект не найден")
    return Access(project, is_manager, is_member)


def require_participant(a: Access):
    if not a.participant:
        raise Forbidden("Внутреннее содержимое проекта доступно только участникам")


def require_manager(a: Access):
    if not a.is_manager:
        raise Forbidden("Действие доступно только менеджеру проекта")


def require_active(project: m.Project):
    if project.status == m.P_ARCHIVED:
        raise Conflict("Проект архивирован: доступен только для чтения")


def member_ids(db: Session, project_id: int) -> list[int]:
    return list(db.scalars(select(m.ProjectMember.user_id).where(m.ProjectMember.project_id == project_id)))


def project_out(db: Session, p: m.Project, full: bool = True) -> dict:
    ids = member_ids(db, p.id)
    out = {"id": p.id, "name": p.name, "status": p.status, "manager_id": p.manager_id,
           "system_manager": p.manager_id is None, "members_count": len(ids)}
    if full:
        out["member_ids"] = ids
    return out


def project_person_out(user: m.User) -> dict:
    return {"id": user.id, "name": f"{user.last_name} {user.first_name}", "status": user.status}


def project_members_out(db: Session, p: m.Project) -> dict:
    manager = db.get(m.User, p.manager_id) if p.manager_id is not None else None
    members = db.scalars(
        select(m.User)
        .join(m.ProjectMember, m.ProjectMember.user_id == m.User.id)
        .where(m.ProjectMember.project_id == p.id)
        .order_by(m.User.last_name, m.User.first_name, m.User.id)
    )
    return {
        "manager": project_person_out(manager) if manager else None,
        "members": [project_person_out(user) for user in members if user.id != p.manager_id],
    }


def create_project(db: Session, manager: m.User, name: str, user_ids: list[int]) -> m.Project:
    p = m.Project(name=name, manager_id=manager.id)
    db.add(p)
    db.flush()
    audit.record(db, "project.created", manager, object_type="project", object_id=p.id, project_id=p.id)
    for uid in sorted(set(user_ids)):
        if add_member_row(db, p, uid):
            audit.record(db, "project.member_added", manager, target=db.get(m.User, uid), project_id=p.id)
    notices.project_event(db, p, "Вас добавили в проект", actor=manager.id)
    db.commit()
    return p


def add_member_row(db: Session, p: m.Project, user_id: int):
    user = db.get(m.User, user_id)
    if not user or user.role == m.ADMIN:
        raise BadRequest(f"Пользователь {user_id} не может быть участником")
    if user.status == m.BLOCKED:
        raise BadRequest(f"Пользователь {user_id} заблокирован")
    if not db.get(m.ProjectMember, (p.id, user_id)):
        db.add(m.ProjectMember(project_id=p.id, user_id=user_id))
        return True
    return False


def list_projects(db: Session, user: m.User) -> list[dict]:
    if user.role == m.ADMIN:
        return [project_out(db, p, full=False) for p in db.scalars(select(m.Project).order_by(m.Project.id))]
    member_of = select(m.ProjectMember.project_id).where(m.ProjectMember.user_id == user.id)
    q = select(m.Project).where((m.Project.manager_id == user.id) | (m.Project.id.in_(member_of))).order_by(m.Project.id)
    return [project_out(db, p) for p in db.scalars(q)]


def add_member(db: Session, p: m.Project, user_id: int, actor: m.User | None = None):
    require_active(p)
    if add_member_row(db, p, user_id):
        audit.record(db, "project.member_added", actor, target=db.get(m.User, user_id), project_id=p.id)
        notices.project_event(db, p, "Вас добавили в проект", {user_id}, p.manager_id)
    db.commit()


def remove_member(db: Session, p: m.Project, user_id: int, actor: m.User | None = None):
    """Исключение участника: снимаем с активных задач, сбрасываем подтверждения - одна транзакция."""
    require_active(p)
    if not db.get(m.ProjectMember, (p.id, user_id)):
        raise NotFound("Пользователь не является участником проекта")
    tasks = db.scalars(select(m.Task).join(m.TaskAssignee, m.TaskAssignee.task_id == m.Task.id).where(
        m.Task.project_id == p.id, m.TaskAssignee.user_id == user_id, m.Task.status.in_(m.OPEN_TASK))).all()
    for t in tasks:
        assignees = db.scalars(select(m.TaskAssignee).where(m.TaskAssignee.task_id == t.id)).all()
        if len(assignees) == 1:
            db.rollback()
            raise Conflict(f"Участник — единственный исполнитель задачи «{t.name}». Назначьте замену или архивируйте задачу")
    for t in tasks:
        for a in db.scalars(select(m.TaskAssignee).where(m.TaskAssignee.task_id == t.id)):
            if a.user_id == user_id:
                db.delete(a)
            else:
                a.ready_at = None
        if t.status == m.IN_REVIEW:
            t.status = m.IN_PROGRESS
    db.delete(db.get(m.ProjectMember, (p.id, user_id)))
    target = db.get(m.User, user_id)
    for t in tasks:
        audit.record(db, "task.assignee_removed", actor, target=target, object_type="task", object_id=t.id, project_id=p.id)
    audit.record(db, "project.member_removed", actor, target=target, project_id=p.id)
    if user_id != p.manager_id:
        notices.revoke_project(db, p, user_id)
    db.commit()


def archive_project(db: Session, p: m.Project, actor: m.User | None = None):
    require_active(p)
    p.status = m.P_ARCHIVED
    audit.record(db, "project.archived", actor, object_type="project", object_id=p.id, project_id=p.id)
    notices.project_event(db, p, "Проект в архиве", actor=p.manager_id)
    db.commit()


def assign_manager(db: Session, p: m.Project, manager_id: int, actor: m.User | None = None):
    """Администратор назначает (или заменяет) руководителя проекта."""
    user = db.get(m.User, manager_id)
    if not user or user.role != m.MANAGER or user.status != m.ACTIVE:
        raise BadRequest("Руководителем может быть только активный менеджер проектов")
    previous = p.manager_id
    p.manager_id = manager_id
    if previous != manager_id:
        action = "project.manager_assigned" if previous is None else "project.manager_replaced"
        audit.record(db, action, actor, target=user, project_id=p.id)
        if previous and not db.get(m.ProjectMember, (p.id, previous)):
            notices.revoke_project(db, p, previous)
        notices.project_event(db, p, "Вы назначены руководителем", {manager_id})
    db.commit()


# ---------------- обсуждения ----------------
def get_discussion(db: Session, user: m.User, discussion_id: int) -> tuple[m.Discussion, Access]:
    d = db.get(m.Discussion, discussion_id)
    if not d:
        raise NotFound("Обсуждение не найдено")
    a = get_access(db, user, d.project_id)
    require_participant(a)
    return d, a


def create_discussion(db: Session, a: Access, name: str, actor: m.User | None = None) -> m.Discussion:
    require_manager(a)
    require_active(a.project)
    if db.scalar(select(m.Discussion).where(m.Discussion.project_id == a.project.id, m.Discussion.name == name)):
        raise Conflict("Обсуждение с таким названием уже есть")
    d = m.Discussion(project_id=a.project.id, name=name)
    db.add(d)
    db.flush()
    audit.record(db, "discussion.created", actor, object_type="discussion", object_id=d.id, project_id=a.project.id)
    notices.topic(db, a.project, d)
    db.commit()
    return d


def discussion_out(d: m.Discussion) -> dict:
    return {"id": d.id, "project_id": d.project_id, "name": d.name, "status": d.status}


def archive_discussion(db: Session, d: m.Discussion, a: Access):
    require_manager(a)
    d.status = m.P_ARCHIVED
    notices.topic(db, a.project, d)
    db.commit()


def send_discussion_message(db: Session, storage, user: m.User, d: m.Discussion, a: Access, text: str, files) -> dict:
    require_active(a.project)
    if d.status == m.P_ARCHIVED:
        raise Conflict("Обсуждение архивировано")
    if not text.strip() and not files:
        raise BadRequest("Пустое сообщение")
    msg = m.DiscussionMessage(discussion_id=d.id, sender_id=user.id, text=text, has_attachments=bool(files))
    db.add(msg)
    db.flush()
    audit.record(db, "discussion.reply_added", user, object_type="discussion", object_id=d.id, project_id=d.project_id)
    add_attachments(db, storage, m.DiscussionMessageAttachment, {"discussion_message_id": msg.id}, f"discussions/{d.id}", files,
                    actor=user, project_id=d.project_id)
    notices.topic(db, a.project, d, user, msg)
    db.commit()
    return discussion_messages_out(db, storage, d.id, [msg])[0]


def discussion_messages_out(db: Session, storage, discussion_id: int, msgs: list[m.DiscussionMessage]) -> list[dict]:
    if not msgs:
        return []
    att = attachments_by(db, storage, m.DiscussionMessageAttachment,
                         m.DiscussionMessageAttachment.discussion_message_id, [x.id for x in msgs],
                         content_path=f"/discussions/{discussion_id}/attachments")
    sender_ids = {msg.sender_id for msg in msgs}
    authors = {
        user.id: f"{user.last_name} {user.first_name}"
        for user in db.scalars(select(m.User).where(m.User.id.in_(sender_ids)))
    }
    return [{"id": x.id, "discussion_id": x.discussion_id, "sender_id": x.sender_id,
             "sender_name": authors[x.sender_id], "text": x.text,
             "created_at": x.created_at.isoformat(), "attachments": att[x.id]} for x in msgs]


def discussion_history(db: Session, storage, d: m.Discussion, limit: int, before_id: int | None) -> list[dict]:
    q = select(m.DiscussionMessage).where(m.DiscussionMessage.discussion_id == d.id)
    if before_id:
        q = q.where(m.DiscussionMessage.id < before_id)
    msgs = list(db.scalars(q.order_by(m.DiscussionMessage.id.desc()).limit(limit)))[::-1]
    return discussion_messages_out(db, storage, d.id, msgs)


def discussion_attachment_query(discussion_id: int):
    attachment = m.DiscussionMessageAttachment
    return (
        select(attachment)
        .join(m.DiscussionMessage, m.DiscussionMessage.id == attachment.discussion_message_id)
        .where(m.DiscussionMessage.discussion_id == discussion_id)
    )


def discussion_attachments(db: Session, storage, discussion_id: int) -> list[dict]:
    items = db.scalars(discussion_attachment_query(discussion_id).order_by(m.DiscussionMessageAttachment.id.desc()))
    path = f"/discussions/{discussion_id}/attachments"
    return [{**attachment_out(storage, a, content_path=path), "message_id": a.discussion_message_id} for a in items]


def get_discussion_attachment(db: Session, discussion_id: int, attachment_id: int) -> m.DiscussionMessageAttachment:
    attachment = db.scalar(discussion_attachment_query(discussion_id).where(
        m.DiscussionMessageAttachment.id == attachment_id,
    ))
    if attachment is None:
        raise NotFound("Вложение не найдено")
    return attachment
