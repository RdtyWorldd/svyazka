import io

import pytest
from starlette.datastructures import Headers, UploadFile

from app import attachments as att
from app import models as m
from app.errors import BadRequest
from app.storage import FakeStorage

pytestmark = pytest.mark.unit


def upload(name, data=b"data", ctype="text/plain"):
    return UploadFile(file=io.BytesIO(data), filename=name, headers=Headers({"content-type": ctype}))


@pytest.mark.parametrize("ctype,kind", [
    ("image/png", "photo"), ("video/mp4", "video"), ("audio/mpeg", "audio"),
    ("application/pdf", "document"), ("text/plain", "document"), (None, "document"),
])
def test_kind_of(ctype, kind):
    assert att.kind_of(ctype) == kind


def test_add_and_read_attachments(db):
    storage = FakeStorage()
    att.add_attachments(db, storage, m.TaskNoteAttachment, {"note_id": 7}, "tasks/1/notes",
                        [upload("a.png", b"1", "image/png"), upload("b.pdf", b"2", "application/pdf")])
    db.commit()
    assert len(storage.files) == 2
    result = att.attachments_by(db, storage, m.TaskNoteAttachment, m.TaskNoteAttachment.note_id, [7, 8])
    assert [a["type"] for a in result[7]] == ["photo", "document"]
    assert result[8] == []
    assert result[7][0]["url"].startswith("http://fake-storage/tasks/1/notes/")


def test_too_big_file_rejected(db, monkeypatch):
    monkeypatch.setattr(att, "MAX_FILE_BYTES", 3)
    with pytest.raises(BadRequest):
        att.add_attachments(db, FakeStorage(), m.TaskNoteAttachment, {"note_id": 1}, "x", [upload("big.bin", b"1234")])


def test_attachments_by_empty_ids(db):
    assert att.attachments_by(db, FakeStorage(), m.TaskNoteAttachment, m.TaskNoteAttachment.note_id, []) == {}
