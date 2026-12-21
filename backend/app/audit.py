"""Журнал активности (таблица audit_logs).

Запись формируется только из разрешённых полей конкретного типа события. Тексты сообщений
и писем, темы писем, названия задач и обсуждений, имена файлов, ссылки, пароли и токены
сюда не попадают: у record() просто нет параметров для них.

Одна и та же функция entry_out() используется для API истории и для ленты в реальном времени,
поэтому ограничения хранилища, REST и Centrifugo совпадают.
"""
from dataclasses import dataclass, field

from sqlalchemy import event

from app import models as m, realtime
from app.db import SessionLocal

CHANNEL = "admin:audit"

ATTACHMENT_TYPES = frozenset({
    "message_attachment", "discussion_message_attachment", "task_attachment", "task_note_attachment",
    "task_note_comment_attachment", "task_report_attachment", "mail_attachment",
})
TASK_STATUSES = frozenset({m.IN_PROGRESS, m.IN_REVIEW, m.PAUSED, m.COMPLETED, m.ARCHIVED})
ROLES = frozenset({m.EXECUTOR, m.MANAGER, m.ADMIN})

CATEGORIES = {
    "auth": "Авторизация", "message": "Сообщения", "mail": "Почта", "project": "Проекты",
    "discussion": "Обсуждения", "task": "Задачи", "attachment": "Вложения", "admin": "Администрирование",
}


@dataclass(frozen=True)
class Spec:
    label: str
    target: bool = False                       # получатель (пользователь)
    objects: frozenset = field(default_factory=frozenset)   # допустимые типы объекта
    project: bool = False                      # идентификатор проекта
    details: frozenset = field(default_factory=frozenset)   # допустимые значения detail


ACTIONS: dict[str, Spec] = {
    "auth.login": Spec("Вход"),
    "auth.logout": Spec("Выход"),
    "auth.login_failed": Spec("Неудачная попытка входа"),
    "auth.password_changed": Spec("Смена пароля пользователем"),

    "message.sent": Spec("Отправка сообщения", target=True),
    "message.edited": Spec("Редактирование сообщения", target=True, objects=frozenset({"message"})),
    "message.deleted": Spec("Удаление сообщения", target=True, objects=frozenset({"message"})),

    "mail.sent": Spec("Отправка письма", target=True, objects=frozenset({"mail"})),

    "project.created": Spec("Создание проекта", objects=frozenset({"project"}), project=True),
    "project.archived": Spec("Архивирование проекта", objects=frozenset({"project"}), project=True),
    "project.member_added": Spec("Добавление участника", target=True, project=True),
    "project.member_removed": Spec("Исключение участника", target=True, project=True),
    "project.manager_assigned": Spec("Назначение руководителя", target=True, project=True),
    "project.manager_replaced": Spec("Замена руководителя", target=True, project=True,
                                     details=frozenset({"system"})),

    "discussion.created": Spec("Создание темы", objects=frozenset({"discussion"}), project=True),
    "discussion.reply_added": Spec("Ответ в теме", objects=frozenset({"discussion"}), project=True),

    "task.created": Spec("Создание задачи", objects=frozenset({"task"}), project=True),
    "task.assignee_added": Spec("Назначение исполнителя", target=True, objects=frozenset({"task"}), project=True),
    "task.assignee_removed": Spec("Снятие исполнителя", target=True, objects=frozenset({"task"}), project=True),
    "task.status_changed": Spec("Изменение статуса задачи", objects=frozenset({"task"}), project=True,
                                details=TASK_STATUSES),

    "attachment.uploaded": Spec("Загрузка вложения", objects=ATTACHMENT_TYPES, project=True),
    "attachment.downloaded": Spec("Скачивание вложения", objects=ATTACHMENT_TYPES, project=True),
    "attachment.deleted": Spec("Удаление вложения", objects=ATTACHMENT_TYPES, project=True),

    "admin.user_created": Spec("Создание учётной записи", target=True, details=ROLES),
    "admin.user_blocked": Spec("Блокировка учётной записи", target=True),
    "admin.user_unblocked": Spec("Разблокировка учётной записи", target=True),
    "admin.role_changed": Spec("Смена роли", target=True, details=ROLES),
    "admin.password_reset": Spec("Сброс пароля", target=True),
    "admin.session_revoked": Spec("Завершение сессии", target=True, objects=frozenset({"session"})),
}


def category_of(action: str) -> str:
    return action.split(".", 1)[0]


def record(db, action: str, actor: m.User | None = None, *, target: m.User | None = None,
           object_type: str | None = None, object_id: int | None = None, project_id: int | None = None,
           detail: str | None = None) -> m.AuditLog:
    """Добавляет запись в текущую транзакцию. Коммит делает вызывающий код."""
    spec = ACTIONS[action]
    if target is not None and not spec.target:
        raise ValueError(f"{action}: получатель не предусмотрен")
    if object_type is not None and object_type not in spec.objects:
        raise ValueError(f"{action}: объект {object_type} не предусмотрен")
    if (object_type is None) != (object_id is None):
        raise ValueError(f"{action}: тип и идентификатор объекта задаются вместе")
    if project_id is not None and not spec.project:
        raise ValueError(f"{action}: проект не предусмотрен")
    if detail is not None and detail not in spec.details:
        raise ValueError(f"{action}: недопустимое значение detail")
    row = m.AuditLog(
        action=action,
        actor_id=actor.id if actor else None, actor_login=actor.login if actor else None,
        target_user_id=target.id if target else None, target_login=target.login if target else None,
        object_type=object_type, object_id=object_id, project_id=project_id, detail=detail,
    )
    db.add(row)
    db.info.setdefault("audit", []).append(row)
    return row


def attachment_object_type(attachment) -> str:
    return type(attachment).__tablename__[:-1]          # message_attachments -> message_attachment


def attachment_event(db, action: str, actor: m.User, attachment, project_id: int | None = None):
    record(db, action, actor, object_type=attachment_object_type(attachment), object_id=attachment.id,
           project_id=project_id)


def user_ref(user_id: int | None, login: str | None) -> dict | None:
    if user_id is None and login is None:
        return None
    return {"id": user_id, "login": login}


def entry_out(row: m.AuditLog) -> dict:
    """Единственный формат записи журнала наружу (REST и realtime)."""
    spec = ACTIONS.get(row.action)
    category = category_of(row.action)
    return {
        "id": row.id,
        "created_at": m.as_utc(row.created_at).isoformat(),
        "action": row.action,
        "category": category,
        "category_label": CATEGORIES.get(category, category),
        "label": spec.label if spec else row.action,
        "actor": user_ref(row.actor_id, row.actor_login),
        "target": user_ref(row.target_user_id, row.target_login),
        "object": {"type": row.object_type, "id": row.object_id} if row.object_type else None,
        "project_id": row.project_id,
        "detail": row.detail,
    }


def catalog() -> list[dict]:
    return [{"action": code, "category": category_of(code), "category_label": CATEGORIES[category_of(code)],
             "label": spec.label} for code, spec in ACTIONS.items()]


@event.listens_for(SessionLocal, "after_commit")
def publish(db):
    rows = db.info.pop("audit", [])
    for row in rows:
        realtime.publish(CHANNEL, {"event": "audit", "entry": entry_out(row)})


@event.listens_for(SessionLocal, "after_rollback")
def discard(db):
    db.info.pop("audit", None)
