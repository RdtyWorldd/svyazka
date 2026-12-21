import pytest

from app import attachments
from app import models as m
from tests.conftest import fake
from tests.functional.test_projects import _task

pytestmark = pytest.mark.functional


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_lifespan_creates_first_admin(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main
    monkeypatch.setattr(main, "get_storage", lambda: type("S", (), {"ensure_bucket": lambda self: None})())
    with TestClient(main.app) as c:                       # `with` запускает lifespan
        r = c.post("/auth/login", json={"login": "admin", "password": "admin123"})
        assert r.status_code == 200


def test_user_directory_lists_only_active(client, users):
    client.post(f"/admin/users/{users.ids['eve']}/block", headers=users.h("admin"))
    logins = [u["login"] for u in client.get("/users", headers=users.h("ann")).json()]
    assert "eve" not in logins and "ann" in logins


def test_admin_user_list_requires_admin(client, users):
    assert client.get("/admin/users", headers=users.h("ann")).status_code == 403
    assert len(client.get("/admin/users", headers=users.h("admin")).json()) == 6


def test_chat_list_and_unknown_peer(client, users):
    assert client.post("/chats", json={"user_id": 9999}, headers=users.h("ann")).status_code == 404
    client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann"))
    chats = client.get("/chats", headers=users.h("ann")).json()
    assert len(chats) == 1 and chats[0]["peer"]["id"] == users.ids["bob"]
    assert client.get("/chats", headers=users.h("eve")).json() == []


def test_chat_history_pagination(client, users):
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    for i in range(5):
        client.post(f"/chats/{chat}/messages", data={"text": f"m{i}"}, headers=users.h("ann"))
    page = client.get(f"/chats/{chat}/messages?limit=2", headers=users.h("ann")).json()
    assert [x["text"] for x in page] == ["m3", "m4"]
    older = client.get(f"/chats/{chat}/messages?limit=2&before_id={page[0]['id']}", headers=users.h("ann")).json()
    assert [x["text"] for x in older] == ["m1", "m2"]


def test_file_size_limit(client, users, monkeypatch):
    monkeypatch.setattr(attachments, "MAX_FILE_BYTES", 2)
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    r = client.post(f"/chats/{chat}/messages", data={"text": "x"}, files=[("files", ("f.bin", b"123", "x/y"))],
                    headers=users.h("ann"))
    assert r.status_code == 400
    assert client.get(f"/chats/{chat}/messages", headers=users.h("ann")).json() == []     # ничего не сохранилось


def test_project_creation_rejects_bad_members(client, users):
    for bad in (users.ids["admin"], 9999):
        r = client.post("/projects", json={"name": "x", "member_ids": [bad]}, headers=users.h("boss"))
        assert r.status_code == 400
    client.post(f"/admin/users/{users.ids['eve']}/block", headers=users.h("admin"))
    assert client.post("/projects", json={"name": "x", "member_ids": [users.ids["eve"]]},
                       headers=users.h("boss")).status_code == 400


def test_admin_lists_all_projects(client, users, project):
    items = client.get("/projects", headers=users.h("admin")).json()
    assert len(items) == 1 and "member_ids" not in items[0]


def test_archive_twice_conflicts_and_foreign_project_is_hidden(client, users, project):
    assert client.post(f"/projects/{project}/archive", headers=users.h("ann")).status_code == 403
    assert client.post(f"/projects/{project}/archive", headers=users.h("boss")).status_code == 200
    assert client.post(f"/projects/{project}/archive", headers=users.h("boss")).status_code == 409
    assert client.post(f"/projects/{project}/archive", headers=users.h("boss2")).status_code == 404
    assert client.get("/projects/9999", headers=users.h("boss")).status_code == 404


def test_remove_unknown_member(client, users, project):
    assert client.delete(f"/projects/{project}/members/{users.ids['eve']}", headers=users.h("boss")).status_code == 404


def test_task_creation_rolls_back_if_an_attachment_fails(client, users, project, monkeypatch):
    monkeypatch.setattr(attachments, "MAX_FILE_BYTES", 8)
    response = client.post(
        f"/projects/{project}/tasks/with-attachments",
        data={"name": "Задача", "assignee_ids": [users.ids["ann"]]},
        files=[
            ("files", ("ok.txt", b"okay", "text/plain")),
            ("files", ("large.txt", b"0123456789", "text/plain")),
        ],
        headers=users.h("boss"),
    )
    assert response.status_code == 400
    assert "large.txt" in response.json()["detail"]
    assert client.get(f"/projects/{project}/tasks", headers=users.h("ann")).json() == []
    assert not fake.files


def test_task_invalid_transitions(client, users, project):
    t = _task(client, users, project)
    post = lambda st: client.post(f"/tasks/{t}/status", json={"status": st}, headers=users.h("boss")).status_code
    assert post("in_review") == 409          # на проверку только подтверждениями
    assert post("nonsense") == 409
    assert post("in_progress") == 409        # уже в работе


def test_revoke_ready_by_non_assignee(client, users, project):
    t = _task(client, users, project, ("ann",))
    assert client.delete(f"/tasks/{t}/ready", headers=users.h("bob")).status_code == 403


def test_report_missing_and_comment_on_missing_note(client, users, project):
    t = _task(client, users, project)
    assert client.get(f"/tasks/{t}/report", headers=users.h("ann")).status_code == 404
    assert client.post("/notes/9999/comments", data={"text": "x"}, headers=users.h("boss")).status_code == 404
    assert client.get("/tasks/9999", headers=users.h("boss")).status_code == 404


def test_channel_tokens_only_for_participants(client, users, project):
    d = client.post(f"/projects/{project}/discussions", json={"name": "D"}, headers=users.h("boss")).json()["id"]
    t = _task(client, users, project)
    assert client.get(f"/discussions/{d}/token", headers=users.h("ann")).json()["channel"] == f"discussion:{d}"
    assert client.get(f"/tasks/{t}/token", headers=users.h("ann")).json()["channel"] == f"task:{t}"
    assert client.get(f"/discussions/{d}/token", headers=users.h("eve")).status_code == 404
    assert client.get(f"/tasks/{t}/token", headers=users.h("eve")).status_code == 404


def test_blocked_user_cannot_use_existing_token(client, users):
    client.post(f"/admin/users/{users.ids['ann']}/block", headers=users.h("admin"))
    assert client.get("/projects", headers=users.h("ann")).status_code == 403
