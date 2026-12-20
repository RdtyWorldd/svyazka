from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import models as m
from app import audit, realtime
from app.attachments import AttachmentResponse
from app.chats import service
from app.db import get_db
from app.deps import current_user
from app.storage import get_storage

router = APIRouter(prefix="/chats", tags=["chats"])


class ChatIn(BaseModel):
    user_id: int


@router.post("")
def open_chat(body: ChatIn, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    return {"id": service.get_or_create_chat(db, me, body.user_id).id}


@router.get("")
def my_chats(db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    return service.list_chats(db, me)


@router.get("/{chat_id}/messages")
def messages(chat_id: int, limit: int = 50, before_id: int | None = None,
             db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    service.get_chat_for(db, me, chat_id)
    return service.history(db, storage, chat_id, limit, before_id)


@router.post("/{chat_id}/messages", status_code=201)
def send(chat_id: int, text: str = Form(""), files: list[UploadFile] = File(default=[]),
         db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    chat = service.get_chat_for(db, me, chat_id)
    msg = service.send_message(db, storage, me, chat, text, files)
    realtime.publish(f"chat:{chat_id}", {"event": "message"})
    return msg


@router.get("/{chat_id}/attachments")
def attachments(chat_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    service.get_chat_for(db, me, chat_id)
    return service.chat_attachments(db, storage, chat_id)


@router.get("/{chat_id}/attachments/{attachment_id}/content", status_code=200, response_class=AttachmentResponse)
def attachment_content(chat_id: int, attachment_id: int, db: Session = Depends(get_db),
                       me: m.User = Depends(current_user), storage=Depends(get_storage)):
    service.get_chat_for(db, me, chat_id)
    attachment = service.get_chat_attachment(db, chat_id, attachment_id)
    source = storage.open(attachment.object_key)
    audit.attachment_event(db, "attachment.downloaded", me, attachment)
    db.commit()
    return AttachmentResponse(source, attachment)


@router.get("/{chat_id}/token")
def subscribe_token(chat_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    """Токен подписки на канал чата: получить его может только участник."""
    service.get_chat_for(db, me, chat_id)
    channel = f"chat:{chat_id}"
    return {"channel": channel, "token": realtime.subscription_token(me.id, channel)}
