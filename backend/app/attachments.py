"""Общая работа с вложениями."""
from urllib.parse import quote

from fastapi import UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from urllib3 import HTTPResponse

from app.errors import BadRequest

MAX_FILE_BYTES = 20 * 1024 * 1024


def kind_of(content_type: str | None) -> str:
    ct = content_type or ""
    for prefix, kind in (("image/", "photo"), ("video/", "video"), ("audio/", "audio")):
        if ct.startswith(prefix):
            return kind
    return "document"


def add_attachments(db: Session, storage, model, fk: dict, folder: str, files: list[UploadFile],
                    extra: dict | None = None, *, uploaded_keys: list[str] | None = None,
                    actor=None, project_id: int | None = None) -> list:
    """Загружает файлы в хранилище и создаёт строки модели вложений. Коммит делает вызывающий.

    Если передан actor, каждая загрузка попадает в журнал (тип и id вложения, без имени файла).
    """
    rows = []
    for f in files:
        data = f.file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise BadRequest(f"Файл {f.filename} больше 20 МБ")
        name = f.filename or "file"
        key = storage.put(folder, name, data, f.content_type or "application/octet-stream")
        if uploaded_keys is not None:
            uploaded_keys.append(key)
        row = model(type=kind_of(f.content_type), file_name=name, object_key=key, **fk, **(extra or {}))
        db.add(row)
        rows.append(row)
    if actor is not None and rows:
        from app import audit
        db.flush()
        for row in rows:
            audit.attachment_event(db, "attachment.uploaded", actor, row, project_id)
    return rows


def attachment_out(storage, attachment, *, content_path: str | None = None) -> dict:
    url = f"{content_path}/{attachment.id}/content" if content_path else storage.url(attachment.object_key)
    result = {"id": attachment.id, "type": attachment.type, "file_name": attachment.file_name,
              "url": url}
    if content_path and attachment.type != "photo":
        result["download_url"] = url
    return result


def attachments_by(db: Session, storage, model, column, ids: list[int], *, content_path: str | None = None) -> dict[int, list[dict]]:
    result: dict[int, list[dict]] = {i: [] for i in ids}
    if not ids:
        return result
    for a in db.scalars(select(model).where(column.in_(ids)).order_by(model.id)):
        result[getattr(a, column.key)].append(attachment_out(storage, a, content_path=content_path))
    return result


class AttachmentResponse(StreamingResponse):
    def __init__(self, source: HTTPResponse, attachment):
        self.source = source
        content_type = source.headers.get("Content-Type") or "application/octet-stream"
        disposition = "inline" if attachment.type == "photo" and content_type.startswith("image/") else "attachment"
        filename = quote(attachment.file_name, safe="")
        headers = {
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        }
        if size := source.headers.get("Content-Length"):
            headers["Content-Length"] = size
        super().__init__(source.stream(64 * 1024, decode_content=False), media_type=content_type, headers=headers)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.source.close()
            self.source.release_conn()
