import jwt
import pytest

from app import realtime
from app.config import settings
from tests.functional.test_projects import _task

pytestmark = pytest.mark.functional


def test_private_channel_and_preferences(client, users):
    h = users.h("ann")
    assert client.get("/notifications").status_code == 401
    sub = client.get("/notifications/token", headers=h).json()
    claims = jwt.decode(sub["token"], settings.centrifugo_secret, algorithms=["HS256"])
    assert claims["sub"] == str(users.ids["ann"])
    assert sub["channel"] == claims["channel"] == f"user:{users.ids['ann']}"
    data = {"muted": ["chat:1", "project:2"], "quiet": True}
    assert client.put("/notifications/settings", headers=h, json=data).status_code == 200
    assert client.get("/notifications", headers=h).json()["settings"]["muted"] == data["muted"]
    assert client.get("/notifications", headers=users.h("bob")).json()["settings"]["muted"] == []
    assert client.put("/notifications/settings", headers=h, json={"muted": ["*"]}).status_code == 422


def test_chat_read_only_visible_and_private(client, users, monkeypatch):
    a, b = users.h("ann"), users.h("bob")
    cid = client.post("/chats", headers=a, json={"user_id": users.ids["bob"]}).json()["id"]
    events = []
    monkeypatch.setattr(realtime, "broadcast", lambda ids, kind: events.append((ids, kind)))
    def send(text):
        return client.post(f"/chats/{cid}/messages", headers=a, data={"text": text}).json()["id"]
    first, second = send("one"), send("two")
    assert events[-1] == ({users.ids["ann"], users.ids["bob"]}, "chat")
    assert not client.get("/notifications", headers=a).json()["counts"]
    state = client.get("/notifications", headers=b).json()
    assert state["counts"]["chats"] == 2
    assert client.get("/notifications/history", headers=b).json() == []
    third = send("three")
    data = {"scope": f"chat:{cid}", "through": state["latest"][0]["id"], "messages": [second, third]}
    for who, count in [(a, 0), (b, 1), (b, 0)]:
        assert client.post("/notifications/read", headers=who, json=data).json()["changed"] == count
    assert client.get("/notifications", headers=b).json()["messages"][f"chat:{cid}"] == [third, first]


def test_task_history_and_manual_delete(client, users, project):
    a, b = users.h("ann"), users.h("bob")
    tid = _task(client, users, project)
    key = f"task:{tid}"
    data = client.get("/notifications", headers=a).json()
    assert data["counts"][key] == data["counts"][f"tasks:{project}"] == 1
    assert data["counts"]["system"] == data["counts"][f"project:{project}"] == 2
    assert key not in client.get("/notifications", headers=b).json()["counts"]
    row = data["latest"][0]
    assert row["title"] == "P · T"
    assert row["description"] == "Вам назначена задача"
    client.post("/notifications/read", headers=a, json={"scope": key, "through": row["id"]})
    assert client.get("/notifications/history", headers=a).json()[0]["is_read"]
    path = f"/notifications/history/{row['id']}"
    assert client.delete(path, headers=b).status_code == 404
    assert client.delete(path, headers=a).status_code == 204
    assert len(client.get("/notifications/history", headers=a).json()) == 1
    client.post(f"/tasks/{tid}/notes", headers=a, data={"text": "test"})
    assert client.get("/notifications", headers=users.h("boss")).json()["counts"][key] == 1


def test_topic_read_and_lost_access(client, users, project):
    boss, a = users.h("boss"), users.h("ann")
    d = client.post(f"/projects/{project}/discussions", json={"name": "Topic"}, headers=boss).json()["id"]
    url = f"/discussions/{d}/messages"
    client.post(url, headers=boss, data={"text": "one"})
    client.post("/notifications/history/read", headers=a)
    assert client.get("/notifications", headers=a).json()["counts"]["projects"] == 1
    client.delete(f"/projects/{project}/members/{users.ids['ann']}", headers=boss)
    client.post(url, headers=boss, data={"text": "two"})
    assert client.get("/notifications", headers=a).json()["counts"] == {"system": 1}
    assert all(n["path"] == "/projects" for n in client.get("/notifications/history", headers=a).json())


def test_mail_status_does_not_create_system_history(client, users):
    a, b = users.h("ann"), users.h("bob")
    msg = client.post("/mail/messages", headers=a, data={"to": [users.ids["bob"]], "subject": "Смета"}).json()
    summary = client.get("/notifications", headers=b).json()
    assert summary["mail"]["subject"] == "Смета"
    assert summary["mail"]["unread"]
    assert summary["counts"] == {}
    assert client.get("/notifications", headers=a).json()["mail"] is None
    client.get(f"/mail/messages/{msg['id']}", headers=b)
    assert not client.get("/notifications", headers=b).json()["mail"]["unread"]


def test_task_status_reassignment_and_comments(client, users, project):
    task = _task(client, users, project)
    key = f"task:{task}"
    a, b, boss = users.h("ann"), users.h("bob"), users.h("boss")
    path = f"/tasks/{task}"
    client.put(path + "/assignees", json={"assignee_ids": [users.ids["bob"]]}, headers=boss)
    assert "снято" in client.get("/notifications/history", headers=a).json()[0]["description"]
    note = client.post(path + "/notes", data={"text": "новость"}, headers=boss).json()
    client.post(f"/notes/{note['id']}/comments", data={"text": "ответ"}, headers=b)
    comment = client.get("/notifications/history", headers=boss).json()[0]
    assert comment["title"] == "P · T"
    assert "Новый комментарий" in comment["description"] and "Bob" in comment["description"]
    client.post(path + "/ready", headers=b)
    assert client.get("/notifications", headers=boss).json()["counts"][key] == 2
    client.post(path + "/report", data={"text": "готово"}, headers=boss)
    assert "принята" in client.get("/notifications/history", headers=b).json()[0]["description"]
    assert client.get("/notifications", headers=a).json()["counts"][key] == 2


def test_rollback_does_not_publish(db, monkeypatch):
    from app import notifications
    calls = []
    monkeypatch.setattr(realtime, "broadcast", lambda *args: calls.append(args))
    db.begin()
    notifications.signal(db, {1})
    db.rollback()
    db.commit()
    assert not calls


def test_personal_broadcast_unavailable(client, users, monkeypatch):
    import httpx
    calls = []
    monkeypatch.setattr(settings, "centrifugo_url", "http://cf")
    def unavailable(url, json, **kwargs):
        calls.append((url, json))
        raise httpx.ConnectError("unavailable")
    monkeypatch.setattr(httpx, "post", unavailable)
    a, b = users.h("ann"), users.h("bob")
    response = client.post("/projects", json={"name": "P", "member_ids": [users.ids["bob"]]}, headers=users.h("boss"))
    assert response.status_code == 201
    # Audit publications may precede the personal notification broadcast.
    broadcasts = [payload for url, payload in calls if url == "http://cf/api/broadcast"]
    assert len(broadcasts) == 1
    assert set(broadcasts[0]["channels"]) == {f"user:{users.ids['boss']}", f"user:{users.ids['bob']}"}
    assert not client.get("/notifications", headers=a).json()["counts"]
    assert client.get("/notifications", headers=b).json()["counts"]["system"] == 1


def test_discussion_history_survives_read_and_manual_removal(client, users, project):
    boss, a = users.h("boss"), users.h("ann")
    name = "Планы · июнь"
    did = client.post(f"/projects/{project}/discussions", json={"name": name}, headers=boss).json()["id"]
    scope = f"discussion:{did}"

    def history():
        return client.get("/notifications/history", headers=a).json()

    def send():
        client.post(f"/discussions/{did}/messages", headers=boss, data={"text": "test"})
        return history()[0]

    def view(row):
        client.post("/notifications/read", headers=a, json={
            "scope": scope, "through": row["id"], "messages": [row["message_id"]]})

    first = send()
    assert first["title"] == "P · Планы · июнь"
    assert first["description"].startswith("Новое сообщение · ")
    view(first)
    assert history()[0] == {**first, "is_read": True}
    second = send()
    client.post("/notifications/history/read", headers=a)
    assert history()[0]["is_read"]
    counts = client.get("/notifications", headers=a).json()["counts"]
    assert counts[scope] == 1 and "system" not in counts
    assert client.delete(f"/notifications/history/{second['id']}", headers=a).status_code == 204
    assert history()[0]["id"] == first["id"]
    assert client.get("/notifications", headers=a).json()["counts"][scope] == 1
    view(second)
    assert history()[0]["id"] == first["id"]
    assert scope not in client.get("/notifications", headers=a).json()["counts"]


def test_empty_realtime_secret_enables_rest_fallback(client, users, monkeypatch):
    monkeypatch.setattr(settings, "centrifugo_secret", "")
    result = client.get("/realtime/token", headers=users.h("ann"))
    assert result.status_code == 200 and result.json()["enabled"] is False
