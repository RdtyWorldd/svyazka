from datetime import date

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app import models as m
from app import realtime
from app.attachments import AttachmentResponse
from app.db import get_db
from app.deps import current_user
from app.mail import service
from app.storage import get_storage

router = APIRouter(prefix="/mail", tags=["mail"])


def notify(db: Session, msg: m.MailMessage, recipients: list[int]):
    """Сообщаем адресатам о новом письме (личный канал mail:<user_id>)."""
    for uid in recipients:
        user = db.get(m.User, uid)
        realtime.publish(f"mail:{uid}", {"event": "new_mail", "message_id": msg.id, "thread_id": msg.thread_id,
                                         "subject": msg.subject, "unread": service.unread_count(db, user)})


def full(db, storage, me, msg):
    return service.detail_out(db, storage, db.get(m.MailBox, (msg.id, me.id)), msg)


# ---- отправка ----
@router.post("/messages", status_code=201)
def send(to: list[int] = Form(default=[]), subject: str = Form(""), body: str = Form(""),
         files: list[UploadFile] = File(default=[]),
         db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    msg, rcpt = service.compose(db, storage, me, to, subject, body, files)
    notify(db, msg, rcpt)
    return full(db, storage, me, msg)


@router.post("/messages/{message_id}/reply", status_code=201)
def reply(message_id: int, body: str = Form(""), reply_all: bool = Form(False), files: list[UploadFile] = File(default=[]),
          db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    msg, rcpt = service.reply(db, storage, me, message_id, body, files, reply_all)
    notify(db, msg, rcpt)
    return full(db, storage, me, msg)


@router.post("/messages/{message_id}/forward", status_code=201)
def forward(message_id: int, to: list[int] = Form(default=[]), comment: str = Form(""),
            attachment_ids: list[int] = Form(default=[]),
            db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    msg, rcpt = service.forward(db, storage, me, message_id, to, comment, attachment_ids)
    notify(db, msg, rcpt)
    return full(db, storage, me, msg)


# ---- черновики ----
@router.post("/drafts", status_code=201)
def create_draft(to: list[int] = Form(default=[]), subject: str = Form(""), body: str = Form(""),
                 files: list[UploadFile] = File(default=[]),
                 db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    d = service.save_draft(db, storage, me, None, to, subject, body, files)
    return service.detail_out(db, storage, None, d)


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    return service.detail_out(db, storage, None, service.get_draft(db, me, draft_id))


@router.put("/drafts/{draft_id}")
def update_draft(draft_id: int, to: list[int] = Form(default=[]), subject: str = Form(""), body: str = Form(""),
                 remove_attachment_ids: list[int] = Form(default=[]), files: list[UploadFile] = File(default=[]),
                 db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    d = service.save_draft(db, storage, me, service.get_draft(db, me, draft_id), to, subject, body, files, remove_attachment_ids)
    return service.detail_out(db, storage, None, d)


@router.delete("/drafts/{draft_id}", status_code=204)
def delete_draft(draft_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    service.delete_draft(db, service.get_draft(db, me, draft_id))


@router.post("/drafts/{draft_id}/send", status_code=201)
def send_draft(draft_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    msg, rcpt = service.send_draft(db, service.get_draft(db, me, draft_id))
    notify(db, msg, rcpt)
    return full(db, storage, me, msg)


# ---- ящик ----
@router.get("/folders")
def folders(db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    return service.folders_summary(db, me)


@router.get("/unread-count")
def unread_count(db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    return {"unread": service.unread_count(db, me)}


@router.get("/messages")
def list_messages(folder: str = "inbox", limit: int = 50, offset: int = 0,
                  db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    return service.list_folder(db, me, folder, limit, offset)


@router.get("/search")
def search(q: str | None = None, sender_id: int | None = None, date_from: date | None = None, date_to: date | None = None,
           is_read: bool | None = None, has_attachments: bool | None = None,
           db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    return service.search(db, me, q, sender_id, date_from, date_to, is_read, has_attachments)


@router.get("/messages/{message_id}")
def open_message(message_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    return service.open_message(db, storage, me, message_id)


@router.get("/threads/{thread_id}")
def get_thread(thread_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    return service.thread(db, storage, me, thread_id)


def _action(name: str):
    fn = getattr(service, name)

    def handler(message_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
        fn(db, me, message_id)
        return {"ok": True}
    return handler


for _name, _path in (("mark_unread", "unread"), ("archive", "archive"), ("unarchive", "unarchive"),
                     ("trash", "trash"), ("restore", "restore")):
    router.post(f"/messages/{{message_id}}/{_path}")(_action(_name))


@router.post("/messages/{message_id}/star")
def star(message_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    service.set_star(db, me, message_id, True)
    return {"ok": True}


@router.delete("/messages/{message_id}/star")
def unstar(message_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    service.set_star(db, me, message_id, False)
    return {"ok": True}


@router.get("/token")
def token(me: m.User = Depends(current_user)):
    """Токен подписки на личный канал почты mail:<id> (чужой канал получить нельзя)."""
    channel = f"mail:{me.id}"
    return {"channel": channel, "token": realtime.subscription_token(me.id, channel)}


@router.get("/attachments/{attachment_id}/content", status_code=200, response_class=AttachmentResponse)
def attachment_content(attachment_id: int, db: Session = Depends(get_db),
                       me: m.User = Depends(current_user), storage=Depends(get_storage)):
    return AttachmentResponse(*service.attachment_content(db, storage, me, attachment_id))
