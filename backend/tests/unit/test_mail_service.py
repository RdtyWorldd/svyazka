import pytest

from app import models as m
from app.errors import BadRequest, Conflict, NotFound
from app.mail import service as mail
from app.storage import FakeStorage
from tests.conftest import make_user

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("prefix,subject,expected", [
    ("Re:", "План", "Re: План"),
    ("Re:", "Re: План", "Re: План"),
    ("Re:", "RE: План", "RE: План"),
    ("Fwd:", "Re: План", "Fwd: Re: План"),
    ("Fwd:", "fwd: x", "fwd: x"),
])
def test_prefixed(prefix, subject, expected):
    assert mail.prefixed(prefix, subject) == expected


def test_check_recipients(db):
    ann, bob = make_user(db, "ann"), make_user(db, "bob")
    blocked = make_user(db, "bl", status=m.BLOCKED)
    assert mail.check_recipients(db, ann, [bob.id, bob.id], strict=True) == [bob.id]          # дубликаты схлопываются
    for bad in ([], [ann.id], [blocked.id], [999]):
        with pytest.raises(BadRequest):
            mail.check_recipients(db, ann, bad, strict=True)
    assert mail.check_recipients(db, ann, [blocked.id, ann.id], strict=False) == sorted([blocked.id, ann.id])   # черновик мягче
    with pytest.raises(BadRequest):
        mail.check_recipients(db, ann, [999], strict=False)                                     # но несуществующих нельзя


def test_check_sendable():
    mail.check_sendable("x")
    with pytest.raises(BadRequest):
        mail.check_sendable("   ")


def test_compose_creates_boxes_and_thread(db):
    ann, bob = make_user(db, "ann"), make_user(db, "bob")
    msg, rcpt = mail.compose(db, FakeStorage(), ann, [bob.id], " Тема ", "текст", [])
    assert rcpt == [bob.id] and msg.status == m.SENT_STATUS and msg.thread_id == msg.id and msg.subject == "Тема"
    sender_box, rcpt_box = db.get(m.MailBox, (msg.id, ann.id)), db.get(m.MailBox, (msg.id, bob.id))
    assert (sender_box.folder, sender_box.is_read) == (m.SENT, True)
    assert (rcpt_box.folder, rcpt_box.is_read) == (m.INBOX, False)


def test_reply_recipients_logic(db):
    ann, bob, eve = make_user(db, "ann"), make_user(db, "bob"), make_user(db, "eve")
    orig, _ = mail.compose(db, FakeStorage(), ann, [bob.id, eve.id], "S", "b", [])
    r, _ = mail.reply(db, FakeStorage(), bob, orig.id, "x", [], reply_all=False)
    assert mail.recipient_ids(db, r.id) == [ann.id]
    r2, _ = mail.reply(db, FakeStorage(), bob, orig.id, "x", [], reply_all=True)
    assert mail.recipient_ids(db, r2.id) == sorted([ann.id, eve.id])
    assert r2.thread_id == orig.thread_id and r2.kind == "reply"


def test_reply_all_skips_blocked_recipients(db):
    ann, bob, eve = make_user(db, "ann"), make_user(db, "bob"), make_user(db, "eve")
    orig, _ = mail.compose(db, FakeStorage(), ann, [bob.id, eve.id], "S", "b", [])
    eve.status = m.BLOCKED
    db.commit()
    r, _ = mail.reply(db, FakeStorage(), bob, orig.id, "x", [], reply_all=True)
    assert mail.recipient_ids(db, r.id) == [ann.id]
    ann.status = m.BLOCKED
    db.commit()
    with pytest.raises(BadRequest):
        mail.reply(db, FakeStorage(), bob, orig.id, "x", [], reply_all=True)


def test_forward_copies_object_key_not_file(db):
    ann, bob, eve = make_user(db, "ann"), make_user(db, "bob"), make_user(db, "eve")
    storage = FakeStorage()
    orig, _ = mail.compose(db, storage, ann, [bob.id], "S", "b", [])
    db.add(m.MailAttachment(message_id=orig.id, type="document", file_name="f.txt", object_key="mail/1/key-f.txt"))
    db.commit()
    att = db.query(m.MailAttachment).filter_by(message_id=orig.id).one()
    fwd, _ = mail.forward(db, storage, bob, orig.id, [eve.id], "", [att.id, att.id])
    copied = db.query(m.MailAttachment).filter_by(message_id=fwd.id).all()
    assert len(copied) == 1 and copied[0].object_key == att.object_key and copied[0].id != att.id
    assert fwd.thread_id == fwd.id and fwd.parent_id == orig.id


def test_folder_state_machine(db):
    ann, bob = make_user(db, "ann"), make_user(db, "bob")
    msg, _ = mail.compose(db, FakeStorage(), ann, [bob.id], "S", "b", [])
    box = db.get(m.MailBox, (msg.id, bob.id))
    mail.archive(db, bob, msg.id)
    assert box.folder == m.ARCHIVE
    mail.trash(db, bob, msg.id)
    assert (box.folder, box.trashed_from) == (m.TRASH, m.ARCHIVE)
    mail.restore(db, bob, msg.id)
    assert (box.folder, box.trashed_from) == (m.ARCHIVE, None)
    mail.unarchive(db, bob, msg.id)
    assert box.folder == m.INBOX
    with pytest.raises(Conflict):
        mail.unarchive(db, bob, msg.id)
    mail.set_star(db, bob, msg.id, True)
    mail.archive(db, bob, msg.id)
    assert box.is_starred and box.folder == m.ARCHIVE                  # отметка сохраняется при перемещении


def test_get_box_hides_foreign_message(db):
    ann, bob, eve = make_user(db, "ann"), make_user(db, "bob"), make_user(db, "eve")
    msg, _ = mail.compose(db, FakeStorage(), ann, [bob.id], "S", "b", [])
    with pytest.raises(NotFound):
        mail.get_box(db, eve, msg.id)


def test_delete_draft_removes_rows(db):
    ann, bob = make_user(db, "ann"), make_user(db, "bob")
    d = mail.save_draft(db, FakeStorage(), ann, None, [bob.id], "s", "b", [])
    mail.delete_draft(db, d)
    assert db.query(m.MailMessage).count() == 0 and db.query(m.MailRecipient).count() == 0


def test_search_text_matching_in_python(db):
    ann, bob = make_user(db, "ann"), make_user(db, "bob")
    mail.compose(db, FakeStorage(), ann, [bob.id], "ПРИВЕТ", "мир", [])
    assert len(mail.search(db, bob, "привет", None, None, None, None, None)) == 1
    assert len(mail.search(db, bob, "МИР", None, None, None, None, None)) == 1
    assert mail.search(db, bob, "нет такого", None, None, None, None, None) == []
