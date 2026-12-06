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
    assert decode_access_token(create_access_token(42)) == 42


@pytest.mark.parametrize("bad", ["", "garbage", "a.b.c"])
def test_bad_token_returns_none(bad):
    assert decode_access_token(bad) is None


def test_token_signed_with_other_key_rejected():
    forged = jwt.encode({"sub": "1"}, "x" * 40, algorithm="HS256")
    assert decode_access_token(forged) is None


def test_expired_token_rejected():
    expired = jwt.encode({"sub": "1", "exp": 1}, settings.secret_key, algorithm="HS256")
    assert decode_access_token(expired) is None
