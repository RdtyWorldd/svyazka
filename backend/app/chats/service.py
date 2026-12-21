from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from app import audit, models as m, notifications as notices
from app.attachments import add_attachments, attachment_out, attachments_by
from app.errors import BadRequest, Forbidden, NotFound


def get_or_create_chat(db: Session, me: m.User, other_id: int) -> m.Chat:
    if other_id == me.id:
        raise BadRequest("Нельзя создать чат с самим собой")
    if not db.get(m.User, other_id):
        raise NotFound("Пользователь не найден")
    a, b = sorted((me.id, other_id))   # пара неупорядоченная: хранится как (меньший id, больший id)
    chat = db.scalar(select(m.Chat).where(m.Chat.user_1_id == a, m.Chat.user_2_id == b))
    if not chat:
        chat = m.Chat(user_1_id=a, user_2_id=b)
        db.add(chat)
        notices.signal(db, {a, b}, "chats")
        db.commit()
    return chat


def get_chat_for(db: Session, me: m.User, chat_id: int) -> m.Chat:
    chat = db.get(m.Chat, chat_id)
    if not chat or me.id not in (chat.user_1_id, chat.user_2_id):
        raise NotFound("Чат не найден")     # чужой чат не раскрываем
    return chat


def list_chats(db: Session, me: m.User) -> list[dict]:
    peer_id = case((m.Chat.user_1_id == me.id, m.Chat.user_2_id), else_=m.Chat.user_1_id)
    last_message_id = (
        select(m.Message.id)
        .where(m.Message.chat_id == m.Chat.id)
        .order_by(m.Message.id.desc())
        .limit(1)
        .correlate(m.Chat)
        .scalar_subquery()
    )
    query = (
        select(m.Chat.id, m.User, m.Message)
        .join(m.User, m.User.id == peer_id)
        .outerjoin(m.Message, m.Message.id == last_message_id)
        .where(or_(m.Chat.user_1_id == me.id, m.Chat.user_2_id == me.id))
        .order_by(m.Message.created_at.desc().nulls_last(), m.Message.id.desc().nulls_last(), m.Chat.id.desc())
    )
    return [
        {
            "id": chat_id,
            "peer": {"id": peer.id, "name": f"{peer.last_name} {peer.first_name}", "status": peer.status},
            "last_message": {
                "id": msg.id, "sender_id": msg.sender_id, "text": msg.text,
                "created_at": msg.created_at.isoformat(), "has_attachments": msg.has_attachments,
            } if msg else None,
        }
        for chat_id, peer, msg in db.execute(query)
    ]


def send_message(db: Session, storage, me: m.User, chat: m.Chat, text: str, files) -> dict:
    if not text.strip() and not files:
        raise BadRequest("Пустое сообщение")
    peer_id = chat.user_2_id if chat.user_1_id == me.id else chat.user_1_id
    peer = db.get(m.User, peer_id)
    if peer.status == m.BLOCKED:
        raise Forbidden("Собеседник заблокирован: отправка сообщений недоступна")
    msg = m.Message(chat_id=chat.id, sender_id=me.id, text=text, has_attachments=bool(files))
    db.add(msg)
    db.flush()
    audit.record(db, "message.sent", me, target=peer)
    add_attachments(db, storage, m.MessageAttachment, {"message_id": msg.id, "chat_id": chat.id}, f"chats/{chat.id}", files,
                    actor=me)
    notices.record(db, {me.id, peer_id}, me.id, f"chat:{chat.id}",
                   f"Сообщение · {me.first_name} {me.last_name}", f"/messages/{chat.id}", message_id=msg.id)
    db.commit()
    return message_out(db, storage, chat.id, [msg])[0]


def message_out(db: Session, storage, chat_id: int, msgs: list[m.Message]) -> list[dict]:
    att = attachments_by(db, storage, m.MessageAttachment, m.MessageAttachment.message_id,
                         [x.id for x in msgs], content_path=f"/chats/{chat_id}/attachments")
    return [{"id": x.id, "chat_id": x.chat_id, "sender_id": x.sender_id, "text": x.text,
             "created_at": x.created_at.isoformat(), "attachments": att[x.id]} for x in msgs]


def history(db: Session, storage, chat_id: int, limit: int, before_id: int | None) -> list[dict]:
    q = select(m.Message).where(m.Message.chat_id == chat_id)
    if before_id:
        q = q.where(m.Message.id < before_id)
    msgs = list(db.scalars(q.order_by(m.Message.id.desc()).limit(limit)))[::-1]
    return message_out(db, storage, chat_id, msgs)


def chat_attachments(db: Session, storage, chat_id: int) -> list[dict]:
    items = db.scalars(select(m.MessageAttachment).where(m.MessageAttachment.chat_id == chat_id).order_by(m.MessageAttachment.id.desc()))
    return [{**attachment_out(storage, a, content_path=f"/chats/{chat_id}/attachments"), "message_id": a.message_id} for a in items]


def get_chat_attachment(db: Session, chat_id: int, attachment_id: int) -> m.MessageAttachment:
    attachment = db.scalar(select(m.MessageAttachment).where(
        m.MessageAttachment.chat_id == chat_id, m.MessageAttachment.id == attachment_id,
    ))
    if attachment is None:
        raise NotFound("Вложение не найдено")
    return attachment
