"""Почта Связки: письма, личные ящики, цепочки. Доставка — запись в БД, без SMTP/IMAP."""
from datetime import date, datetime, time, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit, models as m, notifications as notices
from app.attachments import add_attachments, attachments_by
from app.errors import BadRequest, Conflict, NotFound

LISTED = (m.INBOX, m.SENT, m.ARCHIVE)           # папки, из которых собираются «Избранное» и поиск
FOLDERS = (m.INBOX, m.SENT, m.ARCHIVE, m.TRASH, "drafts", "starred")


def name_of(u: m.User) -> str:
    return f"{u.last_name} {u.first_name}"


def person(db: Session, user_id: int) -> dict:
    u = db.get(m.User, user_id)
    return {"id": u.id, "name": name_of(u), "status": u.status}


def recipient_ids(db: Session, message_id: int) -> list[int]:
    return list(db.scalars(select(m.MailRecipient.user_id).where(m.MailRecipient.message_id == message_id).order_by(m.MailRecipient.user_id)))


def prefixed(prefix: str, subject: str) -> str:
    """«Re: тема» / «Fwd: тема» без дублирования префикса."""
    return subject if subject.lower().startswith(prefix.lower()) else f"{prefix} {subject}"


# ---------------- проверки ----------------
def check_recipients(db: Session, sender: m.User, ids: list[int], strict: bool) -> list[int]:
    """strict=True — для отправки: нужен хотя бы один активный адресат, не сам автор."""
    uniq = sorted(set(ids))
    for uid in uniq:
        u = db.get(m.User, uid)
        if not u:
            raise BadRequest(f"Пользователь {uid} не найден")
        if strict and u.status != m.ACTIVE:
            raise BadRequest(f"Пользователь {name_of(u)} заблокирован — писать ему нельзя")
        if strict and uid == sender.id:
            raise BadRequest("Нельзя отправить письмо самому себе")
    if strict and not uniq:
        raise BadRequest("Укажите хотя бы одного адресата")
    return uniq


def check_sendable(subject: str):
    if not subject.strip():
        raise BadRequest("Укажите тему письма")


def get_box(db: Session, user: m.User, message_id: int) -> tuple[m.MailBox, m.MailMessage]:
    """Письмо доступно только владельцу ящика; чужое не раскрываем."""
    box = db.get(m.MailBox, (message_id, user.id))
    if not box:
        raise NotFound("Письмо не найдено")
    return box, db.get(m.MailMessage, message_id)


def get_draft(db: Session, user: m.User, draft_id: int) -> m.MailMessage:
    d = db.get(m.MailMessage, draft_id)
    if not d or d.sender_id != user.id:
        raise NotFound("Черновик не найден")
    if d.status != m.DRAFT:
        raise Conflict("Письмо уже отправлено")
    return d


# ---------------- отправка ----------------
def deliver(db: Session, msg: m.MailMessage, to_ids: list[int]) -> list[int]:
    """Превращает письмо в отправленное: кладёт в «Отправленные» автора и «Входящие» адресатов."""
    t = datetime.now(timezone.utc)
    msg.status, msg.sent_at = m.SENT_STATUS, t
    db.add_all(m.MailRecipient(message_id=msg.id, user_id=u) for u in to_ids if db.get(m.MailRecipient, (msg.id, u)) is None)
    if msg.thread_id is None:
        msg.thread_id = msg.id
    db.add(m.MailBox(message_id=msg.id, user_id=msg.sender_id, folder=m.SENT, is_read=True, received_at=t))
    db.add_all(m.MailBox(message_id=msg.id, user_id=u, folder=m.INBOX, is_read=False, received_at=t) for u in to_ids)
    sender = db.get(m.User, msg.sender_id)
    for u in to_ids:          # одна запись журнала на каждого адресата, без темы и текста
        audit.record(db, "mail.sent", sender, target=db.get(m.User, u), object_type="mail", object_id=msg.id)
    notices.signal(db, {*to_ids, msg.sender_id}, "mail")
    db.commit()
    return to_ids


def compose(db: Session, storage, sender: m.User, to: list[int], subject: str, body: str, files,
            kind: str = "new", parent: m.MailMessage | None = None, thread_id: int | None = None,
            copy_attachments: list[m.MailAttachment] | None = None) -> tuple[m.MailMessage, list[int]]:
    """Общий путь отправки нового письма, ответа и пересылки."""
    to_ids = check_recipients(db, sender, to, strict=True)
    check_sendable(subject)
    msg = m.MailMessage(sender_id=sender.id, subject=subject.strip(), body=body, kind=kind,
                        parent_id=parent.id if parent else None, thread_id=thread_id,
                        has_attachments=bool(files or copy_attachments))
    db.add(msg)
    db.flush()
    add_attachments(db, storage, m.MailAttachment, {"message_id": msg.id}, f"mail/{msg.id}", files, actor=sender)
    for a in copy_attachments or []:      # пересылка: тот же объект в хранилище, новая запись
        db.add(m.MailAttachment(message_id=msg.id, type=a.type, file_name=a.file_name, object_key=a.object_key))
    return msg, deliver(db, msg, to_ids)


def reply(db: Session, storage, user: m.User, message_id: int, body: str, files, reply_all: bool):
    box, orig = get_box(db, user, message_id)
    if orig.status != m.SENT_STATUS:
        raise Conflict("Отвечать можно только на отправленные письма")
    others = recipient_ids(db, orig.id)
    if orig.sender_id == user.id:                        # ответ на своё письмо — тем же адресатам
        to = others
    else:
        to = [orig.sender_id] + ([u for u in others if u != user.id] if reply_all else [])
    to = [u for u in to if db.get(m.User, u).status == m.ACTIVE]
    if not to:
        raise BadRequest("Некому отвечать: адресаты заблокированы")
    return compose(db, storage, user, to, prefixed("Re:", orig.subject), body, files,
                   kind="reply", parent=orig, thread_id=orig.thread_id)


def forward(db: Session, storage, user: m.User, message_id: int, to: list[int], comment: str, attachment_ids: list[int]):
    box, orig = get_box(db, user, message_id)
    if orig.status != m.SENT_STATUS:
        raise Conflict("Пересылать можно только отправленные письма")
    own = {a.id: a for a in db.scalars(select(m.MailAttachment).where(m.MailAttachment.message_id == orig.id))}
    unknown = [i for i in attachment_ids if i not in own]
    if unknown:
        raise BadRequest(f"Вложения {unknown} нет в исходном письме")
    names = ", ".join(person(db, u)["name"] for u in recipient_ids(db, orig.id))
    quoted = (f"{comment}\n\n" if comment.strip() else "") + (
        "---------- Пересланное письмо ----------\n"
        f"От: {person(db, orig.sender_id)['name']}\nКому: {names}\nТема: {orig.subject}\n"
        f"Дата: {orig.sent_at:%d.%m.%Y %H:%M}\n\n{orig.body}")
    return compose(db, storage, user, to, prefixed("Fwd:", orig.subject), quoted, [], kind="forward",
                   parent=orig, copy_attachments=[own[i] for i in dict.fromkeys(attachment_ids)])


# ---------------- черновики ----------------
def save_draft(db: Session, storage, user: m.User, draft: m.MailMessage | None, to: list[int], subject: str, body: str,
               files, remove_ids: list[int] | None = None) -> m.MailMessage:
    to_ids = check_recipients(db, user, to, strict=False)
    if draft is None:
        draft = m.MailMessage(sender_id=user.id)
        db.add(draft)
        db.flush()
    draft.updated_at = datetime.now(timezone.utc)
    draft.subject, draft.body = subject, body
    for r in db.scalars(select(m.MailRecipient).where(m.MailRecipient.message_id == draft.id)):
        db.delete(r)
    db.flush()
    db.add_all(m.MailRecipient(message_id=draft.id, user_id=u) for u in to_ids)
    for a in db.scalars(select(m.MailAttachment).where(m.MailAttachment.message_id == draft.id, m.MailAttachment.id.in_(remove_ids or []))):
        audit.attachment_event(db, "attachment.deleted", user, a)
        db.delete(a)
    db.flush()
    add_attachments(db, storage, m.MailAttachment, {"message_id": draft.id}, f"mail/{draft.id}", files, actor=user)
    db.flush()
    draft.has_attachments = db.scalar(select(func.count()).select_from(m.MailAttachment).where(m.MailAttachment.message_id == draft.id)) > 0
    notices.signal(db, {user.id}, "mail")
    db.commit()
    return draft


def delete_draft(db: Session, draft: m.MailMessage):
    owner = db.get(m.User, draft.sender_id)
    for model in (m.MailRecipient, m.MailAttachment):
        for row in db.scalars(select(model).where(model.message_id == draft.id)):
            if model is m.MailAttachment:
                audit.attachment_event(db, "attachment.deleted", owner, row)
            db.delete(row)
    db.delete(draft)
    notices.signal(db, {draft.sender_id}, "mail")
    db.commit()


def send_draft(db: Session, draft: m.MailMessage) -> tuple[m.MailMessage, list[int]]:
    sender = db.get(m.User, draft.sender_id)
    to_ids = check_recipients(db, sender, recipient_ids(db, draft.id), strict=True)
    check_sendable(draft.subject)
    draft.subject = draft.subject.strip()
    return draft, deliver(db, draft, to_ids)


# ---------------- ящик пользователя ----------------
def open_message(db: Session, storage, user: m.User, message_id: int) -> dict:
    box, msg = get_box(db, user, message_id)
    if not box.is_read:
        box.is_read = True              # меняется только статус этого пользователя
        notices.signal(db, {user.id}, "mail")
        db.commit()
    return detail_out(db, storage, box, msg)


def mark_unread(db: Session, user: m.User, message_id: int):
    box, msg = get_box(db, user, message_id)
    if msg.sender_id == user.id:
        raise Conflict("Отправленные письма всегда считаются прочитанными")
    box.is_read = False
    notices.signal(db, {user.id}, "mail")
    db.commit()


def archive(db: Session, user: m.User, message_id: int):
    box, _ = get_box(db, user, message_id)
    if box.folder not in (m.INBOX, m.SENT):
        raise Conflict("В архив можно перенести письмо из «Входящих» или «Отправленных»")
    box.folder = m.ARCHIVE
    notices.signal(db, {user.id}, "mail")
    db.commit()


def unarchive(db: Session, user: m.User, message_id: int):
    box, msg = get_box(db, user, message_id)
    if box.folder != m.ARCHIVE:
        raise Conflict("Письмо не в архиве")
    box.folder = m.SENT if msg.sender_id == user.id else m.INBOX      # исходная папка определяется ролью
    notices.signal(db, {user.id}, "mail")
    db.commit()


def trash(db: Session, user: m.User, message_id: int):
    box, _ = get_box(db, user, message_id)
    if box.folder == m.TRASH:
        raise Conflict("Письмо уже в корзине")
    box.trashed_from, box.folder = box.folder, m.TRASH
    notices.signal(db, {user.id}, "mail")
    db.commit()


def restore(db: Session, user: m.User, message_id: int):
    box, _ = get_box(db, user, message_id)
    if box.folder != m.TRASH:
        raise Conflict("Письмо не в корзине")
    box.folder, box.trashed_from = box.trashed_from or m.INBOX, None
    notices.signal(db, {user.id}, "mail")
    db.commit()


def set_star(db: Session, user: m.User, message_id: int, starred: bool):
    box, _ = get_box(db, user, message_id)
    box.is_starred = starred           # папка не меняется
    notices.signal(db, {user.id}, "mail")
    db.commit()


# ---------------- выдача ----------------
def item_out(db: Session, box: m.MailBox | None, msg: m.MailMessage) -> dict:
    return {"id": msg.id, "thread_id": msg.thread_id, "kind": msg.kind, "sender": person(db, msg.sender_id),
            "subject": msg.subject, "snippet": msg.body[:100], "has_attachments": msg.has_attachments,
            "time": (box.received_at if box else msg.updated_at).isoformat(),
            "folder": box.folder if box else "drafts",
            "is_read": box.is_read if box else True, "is_starred": box.is_starred if box else False}


def list_items(db, rows):
    items = [item_out(db, box, msg) for box, msg in rows]
    if not items:
        return items
    recipients = {item["id"]: [] for item in items}
    r = m.MailRecipient
    query = (select(r.message_id, m.User).join(m.User, m.User.id == r.user_id)
             .where(r.message_id.in_(list(recipients))).order_by(r.message_id, r.user_id))
    for mid, user in db.execute(query):
        recipients[mid].append({"id": user.id, "name": name_of(user), "status": user.status})
    for item in items:
        item["recipients"] = recipients[item["id"]]
    return items


def attachment_content(db: Session, storage, user: m.User, attachment_id: int):
    attachment = db.get(m.MailAttachment, attachment_id)
    if not attachment:
        raise NotFound("Вложение не найдено")
    msg = db.get(m.MailMessage, attachment.message_id)
    if not msg or (msg.sender_id != user.id and not db.get(m.MailBox, (msg.id, user.id))):
        raise NotFound("Вложение не найдено")
    source = storage.open(attachment.object_key)
    audit.attachment_event(db, "attachment.downloaded", user, attachment)
    db.commit()
    return source, attachment


def detail_out(db: Session, storage, box: m.MailBox | None, msg: m.MailMessage) -> dict:
    att = attachments_by(db, storage, m.MailAttachment, m.MailAttachment.message_id, [msg.id],
                         content_path="/mail/attachments")[msg.id]
    return {**item_out(db, box, msg), "body": msg.body, "parent_id": msg.parent_id, "status": msg.status,
            "recipients": [person(db, u) for u in recipient_ids(db, msg.id)], "attachments": att,
            "sent_at": msg.sent_at.isoformat() if msg.sent_at else None}


def unread_count(db: Session, user: m.User) -> int:
    return db.scalar(select(func.count()).select_from(m.MailBox).where(
        m.MailBox.user_id == user.id, m.MailBox.folder == m.INBOX, m.MailBox.is_read.is_(False)))


def folders_summary(db: Session, user: m.User) -> dict:
    out = {}
    for f in (m.INBOX, m.SENT, m.ARCHIVE, m.TRASH):
        total = db.scalar(select(func.count()).select_from(m.MailBox).where(m.MailBox.user_id == user.id, m.MailBox.folder == f))
        out[f] = {"total": total, "unread": unread_count(db, user) if f == m.INBOX else 0}
    out["drafts"] = {"total": db.scalar(select(func.count()).select_from(m.MailMessage).where(
        m.MailMessage.sender_id == user.id, m.MailMessage.status == m.DRAFT)), "unread": 0}
    out["starred"] = {"total": db.scalar(select(func.count()).select_from(m.MailBox).where(
        m.MailBox.user_id == user.id, m.MailBox.is_starred.is_(True), m.MailBox.folder.in_(LISTED))), "unread": 0}
    return out


def list_folder(db: Session, user: m.User, folder: str, limit: int, offset: int) -> list[dict]:
    if folder not in FOLDERS:
        raise BadRequest(f"Неизвестная папка. Доступно: {', '.join(FOLDERS)}")
    if folder == "drafts":
        q = select(m.MailMessage).where(m.MailMessage.sender_id == user.id, m.MailMessage.status == m.DRAFT)
        drafts = db.scalars(q.order_by(m.MailMessage.updated_at.desc(), m.MailMessage.id.desc()).limit(limit).offset(offset))
        return list_items(db, ((None, d) for d in drafts))
    q = select(m.MailBox, m.MailMessage).join(m.MailMessage, m.MailMessage.id == m.MailBox.message_id).where(m.MailBox.user_id == user.id)
    q = q.where(m.MailBox.is_starred.is_(True), m.MailBox.folder.in_(LISTED)) if folder == "starred" else q.where(m.MailBox.folder == folder)
    rows = db.execute(q.order_by(m.MailBox.received_at.desc(), m.MailMessage.id.desc()).limit(limit).offset(offset))
    return list_items(db, rows)


def thread(db: Session, storage, user: m.User, thread_id: int) -> list[dict]:
    """Цепочка: только письма, которые пользователь отправил или получил (и не удалил в корзину)."""
    rows = db.execute(select(m.MailBox, m.MailMessage).join(m.MailMessage, m.MailMessage.id == m.MailBox.message_id).where(
        m.MailBox.user_id == user.id, m.MailMessage.thread_id == thread_id, m.MailBox.folder != m.TRASH,
    ).order_by(m.MailMessage.sent_at, m.MailMessage.id)).all()
    if not rows:
        raise NotFound("Цепочка не найдена")
    return [detail_out(db, storage, b, msg) for b, msg in rows]


def search(db: Session, user: m.User, q: str | None, sender_id: int | None, date_from: date | None,
           date_to: date | None, is_read: bool | None, has_attachments: bool | None, limit: int = 100) -> list[dict]:
    """Поиск по темe и тексту среди писем пользователя (без корзины и черновиков)."""
    stmt = select(m.MailBox, m.MailMessage).join(m.MailMessage, m.MailMessage.id == m.MailBox.message_id).where(
        m.MailBox.user_id == user.id, m.MailBox.folder.in_(LISTED))
    if sender_id is not None:
        stmt = stmt.where(m.MailMessage.sender_id == sender_id)
    if date_from:
        stmt = stmt.where(m.MailMessage.sent_at >= datetime.combine(date_from, time.min))
    if date_to:
        stmt = stmt.where(m.MailMessage.sent_at <= datetime.combine(date_to, time.max))
    if is_read is not None:
        stmt = stmt.where(m.MailBox.is_read.is_(is_read))
    if has_attachments is not None:
        stmt = stmt.where(m.MailMessage.has_attachments.is_(has_attachments))
    needle = (q or "").strip().casefold()
    out = []
    for box, msg in db.execute(stmt.order_by(m.MailBox.received_at.desc(), m.MailMessage.id.desc())):
        # casefold в Python — чтобы кириллица искалась без учёта регистра и в SQLite, и в PostgreSQL
        if needle and needle not in msg.subject.casefold() and needle not in msg.body.casefold():
            continue
        out.append((box, msg))
        if len(out) >= limit:
            break
    return list_items(db, out)
