import pytest

from app import models as m

pytestmark = pytest.mark.functional


def test_login_wrong_password(client, users):
    r = client.post("/auth/login", json={"login": "ann", "password": "bad"})
    assert r.status_code == 400


def test_requires_auth(client):
    assert client.get("/me").status_code == 401


def test_attachment_download_routes_are_documented(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    for path in (
        "/chats/{chat_id}/attachments/{attachment_id}/content",
        "/discussions/{discussion_id}/attachments/{attachment_id}/content",
        "/mail/attachments/{attachment_id}/content",
    ):
        assert "200" in paths[path]["get"]["responses"]


def test_only_admin_creates_users(client, users):
    body = {"login": "new", "password": "x", "role": "executor", "first_name": "N", "last_name": "N"}
    assert client.post("/admin/users", json=body, headers=users.h("ann")).status_code == 403
    assert client.post("/admin/users", json=body, headers=users.h("admin")).status_code == 201
    assert client.post("/admin/users", json=body, headers=users.h("admin")).status_code == 409


def test_blocked_user_loses_access(client, users):
    assert client.post(f"/admin/users/{users.ids['ann']}/block", headers=users.h("admin")).status_code == 200
    assert client.get("/me", headers=users.h("ann")).status_code == 403
    assert client.post("/auth/login", json={"login": "ann", "password": "pw"}).status_code == 400
    client.post(f"/admin/users/{users.ids['ann']}/unblock", headers=users.h("admin"))
    assert client.get("/me", headers=users.h("ann")).status_code == 200


def test_chat_pair_is_unordered_and_unique(client, users):
    a = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    b = client.post("/chats", json={"user_id": users.ids["ann"]}, headers=users.h("bob")).json()["id"]
    assert a == b
    assert client.post("/chats", json={"user_id": users.ids["ann"]}, headers=users.h("ann")).status_code == 400


def test_chat_messages_and_attachments(client, users):
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    r = client.post(f"/chats/{chat}/messages", data={"text": "привет"}, files=[
        ("files", ("a.png", b"123", "image/png")),
        ("files", ("план.txt", b"plan", "text/plain")),
    ], headers=users.h("ann"))
    assert r.status_code == 201
    assert r.json()["attachments"][0]["type"] == "photo"
    hist = client.get(f"/chats/{chat}/messages", headers=users.h("bob")).json()
    assert hist[0]["text"] == "привет"
    attachments = client.get(f"/chats/{chat}/attachments", headers=users.h("bob")).json()
    assert [a["file_name"] for a in attachments] == ["план.txt", "a.png"]
    assert attachments[0]["download_url"] == hist[0]["attachments"][1]["download_url"]
    photo = client.get(attachments[1]["url"], headers=users.h("bob"))
    assert photo.status_code == 200 and photo.content == b"123"
    assert photo.headers["content-type"] == "image/png"
    assert photo.headers["content-disposition"].startswith("inline;")
    document = client.get(attachments[0]["download_url"], headers=users.h("bob"))
    assert document.status_code == 200 and document.content == b"plan"
    assert document.headers["content-disposition"] == "attachment; filename*=UTF-8''%D0%BF%D0%BB%D0%B0%D0%BD.txt"
    assert document.headers["cache-control"] == "private, no-store"
    assert client.get(attachments[0]["url"]).status_code == 401
    assert client.get(attachments[0]["url"], headers=users.h("eve")).status_code == 404
    other_chat = client.post("/chats", json={"user_id": users.ids["eve"]}, headers=users.h("ann")).json()["id"]
    wrong_chat = f"/chats/{other_chat}/attachments/{attachments[0]['id']}/content"
    assert client.get(wrong_chat, headers=users.h("ann")).status_code == 404
    # посторонний не видит чат
    assert client.get(f"/chats/{chat}/messages", headers=users.h("eve")).status_code == 404
    assert client.post(f"/chats/{chat}/messages", data={"text": "x"}, headers=users.h("eve")).status_code == 404


def test_chat_list_has_latest_message_and_orders_empty_chats_last(client, users):
    ann = users.h("ann")
    chats = [client.post("/chats", json={"user_id": users.ids[peer]}, headers=ann).json()["id"]
             for peer in ("boss", "bob", "eve")]
    first, second, empty = chats
    for chat_id, text in [(first, "первое"), (second, "в другом чате"), (first, "последнее")]:
        assert client.post(f"/chats/{chat_id}/messages", data={"text": text}, headers=ann).status_code == 201

    items = client.get("/chats", headers=ann).json()
    assert [item["id"] for item in items] == [first, second, empty]
    assert items[0]["last_message"]["text"] == "последнее"
    assert items[0]["last_message"]["sender_id"] == users.ids["ann"]
    assert items[0]["last_message"]["created_at"]
    assert items[2]["last_message"] is None
    assert [item["id"] for item in client.get("/chats", headers=users.h("bob")).json()] == [second]


def test_cannot_write_to_blocked_peer_but_history_stays(client, users):
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    client.post(f"/chats/{chat}/messages", data={"text": "hi"}, headers=users.h("ann"))
    client.post(f"/admin/users/{users.ids['bob']}/block", headers=users.h("admin"))
    assert client.post(f"/chats/{chat}/messages", data={"text": "x"}, headers=users.h("ann")).status_code == 403
    assert len(client.get(f"/chats/{chat}/messages", headers=users.h("ann")).json()) == 1


def test_empty_message_rejected(client, users):
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    assert client.post(f"/chats/{chat}/messages", data={"text": " "}, headers=users.h("ann")).status_code == 400


def test_realtime_tokens(client, users):
    assert "token" in client.get("/realtime/token", headers=users.h("ann")).json()
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    assert client.get(f"/chats/{chat}/token", headers=users.h("ann")).json()["channel"] == f"chat:{chat}"
    assert client.get(f"/chats/{chat}/token", headers=users.h("eve")).status_code == 404
