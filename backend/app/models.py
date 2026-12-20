"""Все таблицы Связки (см. docs/svyazka.md, раздел «Сущности и модели данных»)."""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite возвращает время без часового пояса; в БД всё хранится в UTC."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


# --- роли и статусы (простые строки, чтобы не усложнять) ---
EXECUTOR, MANAGER, ADMIN = "executor", "manager", "admin"
ACTIVE, BLOCKED = "active", "blocked"
P_ACTIVE, P_ARCHIVED = "active", "archived"          # проекты и обсуждения
IN_PROGRESS, IN_REVIEW, COMPLETED, PAUSED, ARCHIVED = "in_progress", "in_review", "completed", "paused", "archived"
OPEN_TASK = (IN_PROGRESS, IN_REVIEW, PAUSED)          # задачи с «живыми» назначениями


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(unique=True, index=True)
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(default=EXECUTOR)
    status: Mapped[str] = mapped_column(default=ACTIVE)
    blocked_at: Mapped[datetime | None] = mapped_column(default=None)
    first_name: Mapped[str]
    last_name: Mapped[str]
    middle_name: Mapped[str | None] = mapped_column(default=None)
    department: Mapped[str | None] = mapped_column(default=None)
    position: Mapped[str | None] = mapped_column(default=None)
    created_at: Mapped[datetime | None] = mapped_column(default=now)        # NULL у записей до миграции
    last_login_at: Mapped[datetime | None] = mapped_column(default=None)    # NULL = ещё не входил
    must_change_password: Mapped[bool] = mapped_column(default=False)


class UserSession(Base):
    """Сессия входа. Идентификатор сессии записан в JWT (claim sid) и проверяется на каждом запросе."""
    __tablename__ = "user_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(default=now)
    last_seen_at: Mapped[datetime] = mapped_column(default=now)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None] = mapped_column(default=None)
    revoke_reason: Mapped[str | None] = mapped_column(default=None)        # logout | admin | blocked | password
    user_agent: Mapped[str | None] = mapped_column(default=None)
    ip: Mapped[str | None] = mapped_column(default=None)


class AuditLog(Base):
    """Журнал активности. Только разрешённые поля (см. app/audit.py), без содержимого и секретов."""
    __tablename__ = "audit_logs"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=now, index=True)
    action: Mapped[str] = mapped_column(index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None, index=True)
    actor_login: Mapped[str | None] = mapped_column(default=None)
    target_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None, index=True)
    target_login: Mapped[str | None] = mapped_column(default=None)
    object_type: Mapped[str | None] = mapped_column(default=None)
    object_id: Mapped[int | None] = mapped_column(default=None)
    project_id: Mapped[int | None] = mapped_column(default=None, index=True)
    detail: Mapped[str | None] = mapped_column(default=None)               # только значения из перечня


# ---------------- личные чаты ----------------
class Chat(Base):
    __tablename__ = "chats"
    __table_args__ = (UniqueConstraint("user_1_id", "user_2_id"), CheckConstraint("user_1_id < user_2_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_1_id: Mapped[int] = mapped_column(ForeignKey("users.id"))   # всегда меньший id
    user_2_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(default=now)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(default="")
    has_attachments: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)


# ---------------- проекты ----------------
class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None)  # NULL = «системный менеджер»
    name: Mapped[str]
    status: Mapped[str] = mapped_column(default=P_ACTIVE)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class ProjectMember(Base):
    __tablename__ = "project_members"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(default=now)


class Discussion(Base):
    __tablename__ = "discussions"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str]
    status: Mapped[str] = mapped_column(default=P_ACTIVE)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class DiscussionMessage(Base):
    __tablename__ = "discussion_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    discussion_id: Mapped[int] = mapped_column(ForeignKey("discussions.id"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(default="")
    has_attachments: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)


# ---------------- задачи ----------------
class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str]
    description: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default=IN_PROGRESS)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class TaskAssignee(Base):
    __tablename__ = "task_assignees"
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(default=now)
    ready_at: Mapped[datetime | None] = mapped_column(default=None)


class TaskNote(Base):
    __tablename__ = "task_notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(default="")
    has_comments: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class TaskNoteComment(Base):
    __tablename__ = "task_note_comments"
    id: Mapped[int] = mapped_column(primary_key=True)
    note_id: Mapped[int] = mapped_column(ForeignKey("task_notes.id"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=now)


class TaskReport(Base):
    __tablename__ = "task_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), unique=True)
    manager_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(default=now)


# ---------------- вложения: отдельная таблица на каждый вид взаимодействия ----------------
class AttachmentMixin:
    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str]                      # photo | document | video | audio
    file_name: Mapped[str]
    object_key: Mapped[str]                # ключ объекта в MinIO
    created_at: Mapped[datetime] = mapped_column(default=now)


class MessageAttachment(AttachmentMixin, Base):
    __tablename__ = "message_attachments"
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id"), index=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id"), index=True)   # денормализация (раздел «вложения чата»)


class DiscussionMessageAttachment(AttachmentMixin, Base):
    __tablename__ = "discussion_message_attachments"
    discussion_message_id: Mapped[int] = mapped_column(ForeignKey("discussion_messages.id"), index=True)


class TaskAttachment(AttachmentMixin, Base):
    __tablename__ = "task_attachments"
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)


class TaskNoteAttachment(AttachmentMixin, Base):
    __tablename__ = "task_note_attachments"
    note_id: Mapped[int] = mapped_column(ForeignKey("task_notes.id"), index=True)


class TaskNoteCommentAttachment(AttachmentMixin, Base):
    __tablename__ = "task_note_comment_attachments"
    comment_id: Mapped[int] = mapped_column(ForeignKey("task_note_comments.id"), index=True)


class TaskReportAttachment(AttachmentMixin, Base):
    __tablename__ = "task_report_attachments"
    report_id: Mapped[int] = mapped_column(ForeignKey("task_reports.id"), index=True)


# ---------------- почта ----------------
# Папки личного ящика. «Черновики» и «Избранное» — отдельные выборки, не значения folder.
INBOX, SENT, ARCHIVE, TRASH = "inbox", "sent", "archive", "trash"
DRAFT, SENT_STATUS = "draft", "sent"


class MailMessage(Base):
    """Письмо (или черновик). Одно письмо хранится один раз и разделяется между ящиками через MailBox."""
    __tablename__ = "mail_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    subject: Mapped[str] = mapped_column(default="")
    body: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default=DRAFT)                     # draft | sent
    kind: Mapped[str] = mapped_column(default="new")                       # new | reply | forward
    thread_id: Mapped[int | None] = mapped_column(default=None, index=True)  # id первого письма цепочки
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("mail_messages.id"), default=None)
    has_attachments: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    sent_at: Mapped[datetime | None] = mapped_column(default=None)


class MailRecipient(Base):
    """Адресаты письма или черновика («Кому»)."""
    __tablename__ = "mail_recipients"
    message_id: Mapped[int] = mapped_column(ForeignKey("mail_messages.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)


class MailBox(Base):
    """Состояние письма в личном ящике одного пользователя (папка, прочтение, избранное)."""
    __tablename__ = "mail_boxes"
    message_id: Mapped[int] = mapped_column(ForeignKey("mail_messages.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True, index=True)
    folder: Mapped[str] = mapped_column(index=True)                        # inbox | sent | archive | trash
    trashed_from: Mapped[str | None] = mapped_column(default=None)         # откуда удалили, для восстановления
    is_read: Mapped[bool] = mapped_column(default=False)
    is_starred: Mapped[bool] = mapped_column(default=False)
    received_at: Mapped[datetime] = mapped_column(default=now)


class MailAttachment(AttachmentMixin, Base):
    __tablename__ = "mail_attachments"
    message_id: Mapped[int] = mapped_column(ForeignKey("mail_messages.id"), index=True)


class Notification(Base):
    """Системное событие или отметка ещё не просмотренного сообщения."""
    __tablename__ = "notifications"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    scope: Mapped[str] = mapped_column(index=True)
    project_id: Mapped[int | None] = mapped_column(default=None)
    message_id: Mapped[int | None] = mapped_column(default=None)
    title: Mapped[str]
    path: Mapped[str]
    is_read: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)


class ReadPosition(Base):
    __tablename__ = "read_positions"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    scope: Mapped[str] = mapped_column(primary_key=True)
    message_id: Mapped[int]


class NotificationSettings(Base):
    __tablename__ = "notification_settings"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    sound: Mapped[bool] = mapped_column(default=True)
    popup: Mapped[bool] = mapped_column(default=True)
    desktop: Mapped[bool] = mapped_column(default=False)
    quiet: Mapped[bool] = mapped_column(default=False)
    muted: Mapped[str] = mapped_column(default="")


class DiscussionNoticeState(Base):
    """Действие в центре уведомлений до просмотра сообщения в самой теме."""
    __tablename__ = "discussion_notice_states"
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id", ondelete="CASCADE"), primary_key=True)
    dismissed: Mapped[bool] = mapped_column(default=False)
