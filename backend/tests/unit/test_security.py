import jwt
import pytest

from app.config import settings
from app.security import create_access_token, decode_access_token, hash_password, verify_password

pytestmark = pytest.mark.unit


def test_password_hash_roundtrip():
    h = hash_password("secret")
    assert h != "secret"
    assert verify_password("secret", h)
    assert not verify_password("other", h)


def test_hashes_are_salted():
    assert hash_password("same") != hash_password("same")


def test_token_roundtrip():
    assert decode_access_token(create_access_token(42, 7)) == (42, 7)


def test_token_without_session_rejected():
    legacy = jwt.encode({"sub": "1"}, settings.secret_key, algorithm="HS256")
    assert decode_access_token(legacy) is None


@pytest.mark.parametrize("bad", ["", "garbage", "a.b.c"])
def test_bad_token_returns_none(bad):
    assert decode_access_token(bad) is None


def test_token_signed_with_other_key_rejected():
    forged = jwt.encode({"sub": "1"}, "x" * 40, algorithm="HS256")
    assert decode_access_token(forged) is None


def test_expired_token_rejected():
    expired = jwt.encode({"sub": "1", "exp": 1}, settings.secret_key, algorithm="HS256")
    assert decode_access_token(expired) is None


def test_audit_rejects_fields_outside_allowed_set():
    from app import audit
    from app import models as m

    class Fake:
        info: dict = {}

        def add(self, row):
            self.row = row

    db = Fake()
    user = m.User(id=1, login="ann")
    audit.record(db, "message.sent", user, target=user)
    assert db.row.actor_login == "ann" and db.row.target_login == "ann"
    with pytest.raises(ValueError):
        audit.record(db, "auth.login", user, target=user)                       # у входа нет получателя
    with pytest.raises(ValueError):
        audit.record(db, "task.status_changed", user, object_type="task", object_id=1, detail="любой текст")
    with pytest.raises(ValueError):
        audit.record(db, "attachment.downloaded", user, object_type="file_name.txt", object_id=1)
    with pytest.raises(ValueError):
        audit.record(db, "message.sent", user, project_id=5)
