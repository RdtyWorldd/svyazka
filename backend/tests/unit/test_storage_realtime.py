import httpx
import jwt
import pytest

from app import realtime
from app.config import settings
from app.errors import NotFound
from app.storage import FakeStorage

pytestmark = pytest.mark.unit


def test_fake_storage_put_and_url():
    s = FakeStorage()
    key = s.put("chats/1", "f.txt", b"hello", "text/plain")
    assert key.startswith("chats/1/") and key.endswith("-f.txt")
    assert s.files[key] == (b"hello", "text/plain")
    assert s.url(key).endswith(key)


def test_fake_storage_open_returns_stored_bytes():
    s = FakeStorage()
    key = s.put("a", "f.txt", b"hello", "text/plain")
    resp = s.open(key)
    assert resp.read() == b"hello"
    assert resp.headers["Content-Type"] == "text/plain"


def test_fake_storage_open_missing_key_raises_not_found():
    with pytest.raises(NotFound):
        FakeStorage().open("missing")


def test_fake_storage_keys_are_unique():
    s = FakeStorage()
    assert s.put("a", "f", b"1", "x") != s.put("a", "f", b"1", "x")


def test_connection_token_claims():
    claims = jwt.decode(realtime.connection_token(5), settings.centrifugo_secret, algorithms=["HS256"])
    assert claims["sub"] == "5" and "exp" in claims


def test_subscription_token_is_bound_to_channel():
    claims = jwt.decode(realtime.subscription_token(5, "chat:1"), settings.centrifugo_secret, algorithms=["HS256"])
    assert claims["sub"] == "5" and claims["channel"] == "chat:1"


def test_publish_disabled_without_url(monkeypatch):
    monkeypatch.setattr(settings, "centrifugo_url", "")
    called = []
    monkeypatch.setattr(realtime.httpx, "post", lambda *a, **k: called.append(1))
    realtime.publish("chat:1", {"x": 1})
    assert called == []


def test_publish_sends_request(monkeypatch):
    monkeypatch.setattr(settings, "centrifugo_url", "http://cf:8000")
    monkeypatch.setattr(settings, "centrifugo_api_key", "KEY")
    sent = {}

    def fake_post(url, json, headers, timeout):
        sent.update(url=url, json=json, headers=headers)

    monkeypatch.setattr(realtime.httpx, "post", fake_post)
    realtime.publish("task:3", {"event": "status"})
    assert sent["url"] == "http://cf:8000/api/publish"
    assert sent["json"] == {"channel": "task:3", "data": {"event": "status"}}
    assert sent["headers"]["X-API-Key"] == "KEY"


def test_publish_failure_is_not_fatal(monkeypatch):
    monkeypatch.setattr(settings, "centrifugo_url", "http://cf:8000")

    def boom(*a, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(realtime.httpx, "post", boom)
    realtime.publish("chat:1", {})      # не должно бросать исключение
