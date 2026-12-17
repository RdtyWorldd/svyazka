from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app import realtime
from app.attachments import AttachmentResponse
from app.db import get_db
from app.deps import current_user, require_role
from app.projects import service
from app.storage import get_storage

router = APIRouter(tags=["projects"])


class ProjectIn(BaseModel):
    name: str
    member_ids: list[int] = []


class UserRef(BaseModel):
    user_id: int


class ManagerIn(BaseModel):
    manager_id: int


class DiscussionIn(BaseModel):
    name: str


@router.post("/projects", status_code=201)
def create(body: ProjectIn, db: Session = Depends(get_db), me: m.User = Depends(require_role(m.MANAGER))):
    return service.project_out(db, service.create_project(db, me, body.name, body.member_ids))


@router.get("/projects")
def my_projects(db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    return service.list_projects(db, me)


@router.get("/projects/{project_id}")
def get_project(project_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = service.get_access(db, me, project_id)
    return service.project_out(db, a.project, full=a.participant)   # админу — только организационные данные


@router.get("/projects/{project_id}/members")
def list_members(project_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = service.get_access(db, me, project_id)
    service.require_participant(a)
    return service.project_members_out(db, a.project)


@router.post("/projects/{project_id}/members", status_code=201)
def add_member(project_id: int, body: UserRef, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = service.get_access(db, me, project_id)
    service.require_manager(a)
    service.add_member(db, a.project, body.user_id)
    return service.project_out(db, a.project)


@router.delete("/projects/{project_id}/members/{user_id}")
def remove_member(project_id: int, user_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = service.get_access(db, me, project_id)
    service.require_manager(a)
    service.remove_member(db, a.project, user_id)
    return service.project_out(db, a.project)


@router.post("/projects/{project_id}/archive")
def archive(project_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = service.get_access(db, me, project_id)
    service.require_manager(a)
    service.archive_project(db, a.project)
    return service.project_out(db, a.project)


@router.put("/admin/projects/{project_id}/manager")
def assign_manager(project_id: int, body: ManagerIn, db: Session = Depends(get_db),
                   _: m.User = Depends(require_role(m.ADMIN))):
    p = db.get(m.Project, project_id)
    if not p:
        from app.errors import NotFound
        raise NotFound("Проект не найден")
    service.assign_manager(db, p, body.manager_id)
    return service.project_out(db, p, full=False)


# ---- обсуждения ----
@router.post("/projects/{project_id}/discussions", status_code=201)
def create_discussion(project_id: int, body: DiscussionIn, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = service.get_access(db, me, project_id)
    return service.discussion_out(service.create_discussion(db, a, body.name))


@router.get("/projects/{project_id}/discussions")
def list_discussions(project_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    a = service.get_access(db, me, project_id)
    service.require_participant(a)
    items = db.scalars(select(m.Discussion).where(m.Discussion.project_id == project_id).order_by(m.Discussion.id))
    return [service.discussion_out(d) for d in items]


@router.post("/discussions/{discussion_id}/archive")
def archive_discussion(discussion_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    d, a = service.get_discussion(db, me, discussion_id)
    service.archive_discussion(db, d, a)
    return service.discussion_out(d)


@router.get("/discussions/{discussion_id}/messages")
def discussion_messages(discussion_id: int, limit: int = 50, before_id: int | None = None,
                        db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    d, _ = service.get_discussion(db, me, discussion_id)
    return service.discussion_history(db, storage, d, limit, before_id)


@router.post("/discussions/{discussion_id}/messages", status_code=201)
def send_discussion_message(discussion_id: int, text: str = Form(""), files: list[UploadFile] = File(default=[]),
                            db: Session = Depends(get_db), me: m.User = Depends(current_user), storage=Depends(get_storage)):
    d, a = service.get_discussion(db, me, discussion_id)
    msg = service.send_discussion_message(db, storage, me, d, a, text, files)
    realtime.publish(f"discussion:{discussion_id}", {"event": "message"})
    return msg


@router.get("/discussions/{discussion_id}/attachments")
def discussion_attachments(discussion_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user),
                           storage=Depends(get_storage)):
    d, _ = service.get_discussion(db, me, discussion_id)
    return service.discussion_attachments(db, storage, d.id)


@router.get("/discussions/{discussion_id}/attachments/{attachment_id}/content", status_code=200, response_class=AttachmentResponse)
def discussion_attachment_content(discussion_id: int, attachment_id: int, db: Session = Depends(get_db),
                                  me: m.User = Depends(current_user), storage=Depends(get_storage)):
    d, _ = service.get_discussion(db, me, discussion_id)
    attachment = service.get_discussion_attachment(db, d.id, attachment_id)
    return AttachmentResponse(storage.open(attachment.object_key), attachment)


@router.get("/discussions/{discussion_id}/token")
def discussion_token(discussion_id: int, db: Session = Depends(get_db), me: m.User = Depends(current_user)):
    service.get_discussion(db, me, discussion_id)
    channel = f"discussion:{discussion_id}"
    return {"channel": channel, "token": realtime.subscription_token(me.id, channel)}
