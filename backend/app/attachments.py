"""Общая работа с вложениями: пять таблиц, один код."""
from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import BadRequest

MAX_FILE_BYTES = 20 * 1024 * 1024


def kind_of(content_type: str | None) -> str:
    ct = content_type or ""
    for prefix, kind in (("image/", "photo"), ("video/", "video"), ("audio/", "audio")):
        if ct.startswith(prefix):
            return kind
    return "document"


def add_attachments(db: Session, storage, model, fk: dict, folder: str, files: list[UploadFile], extra: dict | None = None):
    """Загружает файлы в хранилище и создаёт строки модели вложений. Коммит делает вызывающий."""
    for f in files:
        data = f.file.read()
        if len(data) > MAX_FILE_BYTES:
            raise BadRequest(f"Файл {f.filename} больше 20 МБ")
        name = f.filename or "file"
        key = storage.put(folder, name, data, f.content_type or "application/octet-stream")
        db.add(model(type=kind_of(f.content_type), file_name=name, object_key=key, **fk, **(extra or {})))


def attachments_by(db: Session, storage, model, column, ids: list[int]) -> dict[int, list[dict]]:
    result: dict[int, list[dict]] = {i: [] for i in ids}
    if not ids:
        return result
    for a in db.scalars(select(model).where(column.in_(ids)).order_by(model.id)):
        result[getattr(a, column.key)].append(
            {"id": a.id, "type": a.type, "file_name": a.file_name, "url": storage.url(a.object_key)})
    return result
