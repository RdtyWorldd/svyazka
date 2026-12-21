from typing import Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app import audit, realtime
from app.attachments import AttachmentResponse
from app.db import get_db
from app.deps import current_user
from app.projects.service import get_access, require_participant
from app.storage import get_storage
from app.tasks import service

router = APIRouter(tags=["tasks"])


class TaskIn(BaseModel):
    name: str
    description: str = ""
    assignee_ids: list[int]


class AssigneesIn(BaseModel):
    assignee_ids: list[int]


class StatusIn(BaseModel):
    status: str


@router.post("/projects/{project_id}/tasks", status_code=201)
def create_task(project_id: int, body: TaskIn, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = get_access(db, me, project_id)
    require_participant(a)
    return service.task_out(db, service.create_task(db, a, body.name, body.description, body.assignee_ids, actor=me))


@router.post("/projects/{project_id}/tasks/with-attachments", status_code=201)
def create_task_with_attachments(project_id: int, name: str = Form(), description: str = Form(""),
                                 assignee_ids: list[int] = Form(), files: list[UploadFile] = File(default=[]),
                                 db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    a = get_access(db, me, project_id)
    require_participant(a)
    task = service.create_task(db, a, name, description, assignee_ids, storage=storage, files=files, actor=me)
    return service.task_details(db, storage, task)


@router.get("/projects/{project_id}/tasks")
def list_tasks(project_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = get_access(db, me, project_id)
    require_participant(a)
    tasks = db.scalars(select(m.Task).where(m.Task.project_id == project_id).order_by(m.Task.id))
    return [service.task_out(db, t) for t in tasks]


@router.get("/tasks/{task_id}")
def get_task(task_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    t, _ = service.get_task(db, me, task_id)
    return service.task_details(db, storage, t)


@router.get("/tasks/{task_id}/attachments/{kind}/{attachment_id}/content", status_code=200, response_class=AttachmentResponse)
def attachment_content(task_id: int, kind: Literal["description", "notes", "comments", "report"], attachment_id: int,
                       db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    t, _ = service.get_task(db, me, task_id)
    attachment = service.get_attachment(db, t.id, kind, attachment_id)
    source = storage.open(attachment.object_key)
    audit.attachment_event(db, "attachment.downloaded", me, attachment, t.project_id)
    db.commit()
    return AttachmentResponse(source, attachment)


@router.put("/tasks/{task_id}/assignees")
def set_assignees(task_id: int, body: AssigneesIn, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    t, a = service.get_task(db, me, task_id, for_update=True)
    service.set_assignees(db, t, a, body.assignee_ids, me)
    realtime.publish(f"task:{t.id}", {"event": "assignees_changed"})
    return service.task_out(db, t)


@router.post("/tasks/{task_id}/ready")
def confirm_ready(task_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    t, a = service.get_task(db, me, task_id, for_update=True)
    service.set_ready(db, t, a, me, True)
    realtime.publish(f"task:{t.id}", {"event": "status"})
    return service.task_out(db, t)


@router.delete("/tasks/{task_id}/ready")
def revoke_ready(task_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    t, a = service.get_task(db, me, task_id, for_update=True)
    service.set_ready(db, t, a, me, False)
    realtime.publish(f"task:{t.id}", {"event": "status"})
    return service.task_out(db, t)


@router.post("/tasks/{task_id}/status")
def change_status(task_id: int, body: StatusIn, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    t, a = service.get_task(db, me, task_id, for_update=True)
    service.change_status(db, t, a, body.status, me)
    realtime.publish(f"task:{t.id}", {"event": "status"})
    return service.task_out(db, t)


@router.post("/tasks/{task_id}/report", status_code=201)
def complete(task_id: int, text: str = Form(""), files: list[UploadFile] = File(default=[]),
             db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    t, a = service.get_task(db, me, task_id, for_update=True)
    report = service.complete_task(db, storage, t, a, me, text, files)
    realtime.publish(f"task:{t.id}", {"event": "status"})
    return report


@router.get("/tasks/{task_id}/report")
def get_report(task_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    t, _ = service.get_task(db, me, task_id)
    return service.get_report(db, storage, t)


@router.get("/tasks/{task_id}/notes")
def list_notes(task_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    t, _ = service.get_task(db, me, task_id)
    return service.list_notes(db, storage, t)


@router.post("/tasks/{task_id}/notes", status_code=201)
def add_note(task_id: int, text: str = Form(""), files: list[UploadFile] = File(default=[]),
             db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    t, a = service.get_task(db, me, task_id, for_update=True)
    note = service.add_note(db, storage, t, a, me, text, files)
    realtime.publish(f"task:{t.id}", {"event": "note"})
    return note


@router.post("/notes/{note_id}/comments", status_code=201)
def add_comment(note_id: int, text: str = Form(""), files: list[UploadFile] = File(default=[]),
                db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    comment, task_id = service.add_comment(db, storage, me, note_id, text, files)
    realtime.publish(f"task:{task_id}", {"event": "comment"})
    return comment


@router.get("/tasks/{task_id}/token")
def task_token(task_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    service.get_task(db, me, task_id)
    channel = f"task:{task_id}"
    return {"channel": channel, "token": realtime.subscription_token(me.id, channel)}
