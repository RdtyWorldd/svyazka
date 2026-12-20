"""Раздел «Администрирование»: сценарии из критериев приёмки."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import models as m, realtime
from app.db import SessionLocal

pytestmark = pytest.mark.functional

ADMIN_GETS = ["/admin/overview", "/admin/users", "/admin/projects", "/admin/audit", "/admin/audit/actions",
              "/admin/audit/token", "/admin/stats?start=2026-01-01T00:00:00Z&end=2026-01-02T00:00:00Z"]


def login(client, who, password="pw"):
    r = client.post("/auth/login", json={"login": who, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def audit(client, users, **params):
    r = client.get("/admin/audit", params={"limit": 200, **params}, headers=users.h("admin"))
    assert r.status_code == 200, r.text
    return r.json()["items"]


def actions(client, users, **params):
    return [e["action"] for e in audit(client, users, **params)]


def period(minutes=5):
    at = datetime.now(timezone.utc)
    return {"start": (at - timedelta(minutes=minutes)).isoformat(), "end": (at + timedelta(minutes=minutes)).isoformat()}


@pytest.fixture
def published(monkeypatch):
    """Перехватывает публикации в Centrifugo (лента журнала в реальном времени)."""
    sent = []
    monkeypatch.setattr(realtime, "publish", lambda channel, data: sent.append((channel, data)))
    return sent


# ---------------- доступ ----------------
@pytest.mark.parametrize("who", ["ann", "boss"])
def test_regular_users_get_no_admin_data(client, users, project, who):
    h = users.h(who)
    for path in ADMIN_GETS:
        assert client.get(path, headers=h).status_code == 403, path
    uid = users.ids["bob"]
    assert client.get(f"/admin/users/{uid}", headers=h).status_code == 403
    assert client.get(f"/admin/users/{uid}/sessions", headers=h).status_code == 403
    assert client.post(f"/admin/users/{uid}/block", headers=h).status_code == 403
    assert client.put(f"/admin/users/{uid}/role", json={"role": "admin"}, headers=h).status_code == 403
    assert client.post(f"/admin/users/{uid}/reset-password", json={"temporary_password": "12345678"}, headers=h).status_code == 403
    assert client.put(f"/admin/projects/{project}/manager", json={"manager_id": users.ids["boss2"]}, headers=h).status_code == 403
    assert client.get("/admin/overview").status_code == 401


def test_admin_keeps_own_correspondence_but_not_others(client, users, project):
    # собственный диалог и почта — на общих основаниях
    own = client.post("/chats", json={"user_id": users.ids["ann"]}, headers=users.h("admin")).json()["id"]
    assert client.post(f"/chats/{own}/messages", data={"text": "привет"}, headers=users.h("admin")).status_code == 201
    assert client.get(f"/chats/{own}/messages", headers=users.h("admin")).status_code == 200
    r = client.post("/mail/messages", data={"to": [users.ids["ann"]], "subject": "s", "body": "b"}, headers=users.h("admin"))
    assert r.status_code == 201
    # чужая переписка и внутреннее содержимое проекта недоступны
    other = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    assert client.get(f"/chats/{other}/messages", headers=users.h("admin")).status_code == 404
    assert client.get(f"/chats/{other}/token", headers=users.h("admin")).status_code == 404
    d = client.post(f"/projects/{project}/discussions", json={"name": "Тема"}, headers=users.h("boss")).json()["id"]
    assert client.get(f"/discussions/{d}/messages", headers=users.h("admin")).status_code == 403
    assert client.get(f"/projects/{project}/tasks", headers=users.h("admin")).status_code == 403


# ---------------- обзор ----------------
def test_overview_is_current_state(client, users):
    data = client.get("/admin/overview", headers=users.h("admin")).json()
    assert data["users_total"] == 6
    assert data["users_online"] == 6           # все шесть вошли в фикстуре
    assert data["storage_bytes"] == 0
    assert "as_of" in data and "start" not in data


def test_stats_follow_selected_period(client, users, project):
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    client.post(f"/chats/{chat}/messages", data={"text": "x"}, headers=users.h("ann"))
    client.post("/mail/messages", data={"to": [users.ids["bob"]], "subject": "s"}, headers=users.h("ann"))
    client.post(f"/projects/{project}/tasks", json={"name": "t", "assignee_ids": [users.ids["ann"]]}, headers=users.h("boss"))
    now = client.get("/admin/stats", params=period(), headers=users.h("admin")).json()
    assert now["messages_sent"] == 1 and now["mails_sent"] == 1
    assert now["projects_created"] == 1 and now["tasks_created"] == 1
    assert now["active_users"] == 6 and "вход" in now["active_users_rule"]
    past = {"start": "2020-01-01T00:00:00Z", "end": "2020-02-01T00:00:00Z"}
    old = client.get("/admin/stats", params=past, headers=users.h("admin")).json()
    assert [old[k] for k in ("active_users", "messages_sent", "mails_sent", "projects_created", "tasks_created")] == [0] * 5
    bad = {"start": "2026-02-01T00:00:00Z", "end": "2026-01-01T00:00:00Z"}
    assert client.get("/admin/stats", params=bad, headers=users.h("admin")).status_code == 400


# ---------------- пользователи ----------------
def test_user_card_and_never_logged_in(client, users, project):
    body = {"login": "newbie", "password": "secret-1", "role": "executor", "first_name": "N", "last_name": "N"}
    created = client.post("/admin/users", json=body, headers=users.h("admin"))
    assert created.status_code == 201
    card = created.json()
    assert card["last_login_at"] is None and card["online"] is False and card["created_at"]
    ann = client.get(f"/admin/users/{users.ids['ann']}", headers=users.h("admin")).json()
    assert ann["login"] == "ann" and ann["role"] == "executor" and ann["status"] == "active"
    assert ann["last_login_at"] and ann["online"] is True
    assert ann["projects_count"] == 1 and ann["assigned_tasks_count"] == 0
    assert "password_hash" not in json.dumps(ann)


def test_block_denies_every_request_and_unblock_restores_access(client, users):
    ann = users.ids["ann"]
    r = client.post(f"/admin/users/{ann}/block", headers=users.h("admin"))
    assert r.status_code == 200 and r.json()["status"] == "blocked" and r.json()["online"] is False
    assert client.get("/me", headers=users.h("ann")).status_code == 403
    assert client.get("/chats", headers=users.h("ann")).status_code == 403
    assert client.post("/auth/login", json={"login": "ann", "password": "pw"}).status_code == 400
    assert client.post(f"/admin/users/{ann}/unblock", headers=users.h("admin")).status_code == 200
    assert client.get("/me", headers=users.h("ann")).status_code == 200
    assert client.get("/me", headers=login(client, "ann")).status_code == 200
    assert client.post(f"/admin/users/{users.ids['admin']}/block", headers=users.h("admin")).status_code == 409


def test_change_role_rules(client, users, project):
    url = f"/admin/users/{users.ids['eve']}/role"
    assert client.put(url, json={"role": "king"}, headers=users.h("admin")).status_code == 400
    r = client.put(url, json={"role": "manager"}, headers=users.h("admin"))
    assert r.status_code == 200 and r.json()["role"] == "manager"
    # участник проекта не может стать администратором: иначе получил бы доступ к содержимому
    ann = f"/admin/users/{users.ids['ann']}/role"
    assert client.put(ann, json={"role": "admin"}, headers=users.h("admin")).status_code == 409
    # менеджер, переведённый в исполнители, передаёт активные проекты системному менеджеру
    boss = f"/admin/users/{users.ids['boss']}/role"
    assert client.put(boss, json={"role": "executor"}, headers=users.h("admin")).status_code == 200
    p = next(x for x in client.get("/admin/projects", headers=users.h("admin")).json() if x["id"] == project)
    assert p["system_manager"] is True
    own = f"/admin/users/{users.ids['admin']}/role"
    assert client.put(own, json={"role": "executor"}, headers=users.h("admin")).status_code == 409
    assert "admin.role_changed" in actions(client, users, user_id=users.ids["eve"])


def test_password_reset_forces_change_before_anything_else(client, users):
    ann = users.ids["ann"]
    url = f"/admin/users/{ann}/reset-password"
    assert client.post(url, json={"temporary_password": "short"}, headers=users.h("admin")).status_code == 400
    r = client.post(url, json={"temporary_password": "temp-pass-1"}, headers=users.h("admin"))
    assert r.status_code == 200 and r.json()["must_change_password"] is True
    assert "temp-pass-1" not in r.text
    assert client.get("/me", headers=users.h("ann")).status_code == 401           # старые сессии завершены
    assert client.post("/auth/login", json={"login": "ann", "password": "pw"}).status_code == 400
    h = login(client, "ann", "temp-pass-1")
    assert client.get("/me", headers=h).json()["must_change_password"] is True
    # до смены пароля сервер закрывает остальные функции
    assert client.get("/chats", headers=h).status_code == 403
    assert client.get("/projects", headers=h).status_code == 403
    assert client.get("/notifications/token", headers=h).status_code == 403
    assert client.get("/realtime/token", headers=h).status_code == 403
    bad = {"current_password": "temp-pass-1", "new_password": "temp-pass-1"}
    assert client.post("/auth/change-password", json=bad, headers=h).status_code == 400
    ok = {"current_password": "temp-pass-1", "new_password": "brand-new-9"}
    assert client.post("/auth/change-password", json=ok, headers=h).status_code == 200
    assert client.get("/chats", headers=h).status_code == 200
    assert client.get("/me", headers=login(client, "ann", "brand-new-9")).json()["must_change_password"] is False


def test_sessions_list_and_forced_revoke(client, users):
    ann = users.ids["ann"]
    second = login(client, "ann")
    sessions = client.get(f"/admin/users/{ann}/sessions", headers=users.h("admin")).json()
    assert len(sessions) == 2
    newest = max(s["id"] for s in sessions)
    assert client.delete(f"/admin/users/{ann}/sessions/{newest}", headers=users.h("admin")).status_code == 204
    assert client.get("/me", headers=second).status_code == 401                  # запросы из сессии отклоняются
    assert client.get("/me", headers=users.h("ann")).status_code == 200          # другая сессия работает
    assert client.delete(f"/admin/users/{ann}/sessions/{newest}", headers=users.h("admin")).status_code == 404
    assert client.delete(f"/admin/users/{ann}/sessions", headers=users.h("admin")).json() == {"revoked": 1}
    assert client.get("/me", headers=users.h("ann")).status_code == 401
    assert actions(client, users, action="admin.session_revoked").count("admin.session_revoked") == 2


def test_logout_ends_session(client, users):
    h = login(client, "bob")
    assert client.post("/auth/logout", headers=h).status_code == 204
    assert client.get("/me", headers=h).status_code == 401
    assert "auth.logout" in actions(client, users, user_id=users.ids["bob"])


def test_block_manager_transfers_projects_and_unblock_does_not_return_them(client, users, project):
    boss = users.ids["boss"]
    client.post(f"/admin/users/{boss}/block", headers=users.h("admin"))
    p = next(x for x in client.get("/admin/projects", headers=users.h("admin")).json() if x["id"] == project)
    assert p["manager"] is None and p["system_manager"] is True
    client.post(f"/admin/users/{boss}/unblock", headers=users.h("admin"))
    p = next(x for x in client.get("/admin/projects", headers=users.h("admin")).json() if x["id"] == project)
    assert p["manager"] is None                                                   # нужно отдельное назначение
    entries = audit(client, users, action="project.manager_replaced")
    assert entries[0]["project_id"] == project and entries[0]["detail"] == "system"


# ---------------- проекты ----------------
def test_admin_projects_show_roster_and_replace_manager(client, users, project):
    client.post(f"/projects/{project}/discussions", json={"name": "Секретная тема"}, headers=users.h("boss"))
    client.post(f"/projects/{project}/tasks", json={"name": "Секретная задача", "assignee_ids": [users.ids["ann"]]},
                headers=users.h("boss"))
    r = client.get("/admin/projects", headers=users.h("admin"))
    assert "Секретная" not in r.text
    p = r.json()[0]
    assert p["name"] == "P" and p["status"] == "active" and p["manager"]["login"] == "boss"
    assert sorted(u["login"] for u in p["members"]) == ["ann", "bob"]
    assert p["created_at"] and p["updated_at"]
    url = f"/admin/projects/{project}/manager"
    assert client.put(url, json={"manager_id": users.ids["ann"]}, headers=users.h("admin")).status_code == 400
    r = client.put(url, json={"manager_id": users.ids["boss2"]}, headers=users.h("admin"))
    assert r.status_code == 200 and r.json()["manager"]["login"] == "boss2"
    entry = audit(client, users, action="project.manager_replaced")[0]
    assert entry["target"]["login"] == "boss2" and entry["project_id"] == project


def test_admin_cannot_change_members(client, users, project):
    eve, ann = users.ids["eve"], users.ids["ann"]
    assert client.post(f"/projects/{project}/members", json={"user_id": eve}, headers=users.h("admin")).status_code == 403
    assert client.delete(f"/projects/{project}/members/{ann}", headers=users.h("admin")).status_code == 403
    p = client.get("/admin/projects", headers=users.h("admin")).json()[0]
    assert sorted(u["login"] for u in p["members"]) == ["ann", "bob"]


# ---------------- журнал ----------------
def test_message_mail_and_download_are_logged_but_reading_is_not(client, users, published):
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    msg = client.post(f"/chats/{chat}/messages", data={"text": "hi"}, files=[("files", ("a.txt", b"1", "text/plain"))],
                      headers=users.h("ann")).json()
    att = msg["attachments"][0]["id"]
    mail = client.post("/mail/messages", data={"to": [users.ids["bob"]], "subject": "s", "body": "b"},
                       headers=users.h("ann")).json()
    assert client.get(f"/chats/{chat}/attachments/{att}/content", headers=users.h("bob")).status_code == 200
    history = audit(client, users)
    sent = next(e for e in history if e["action"] == "message.sent")
    assert sent["actor"]["login"] == "ann" and sent["target"]["login"] == "bob"
    mailed = next(e for e in history if e["action"] == "mail.sent")
    assert mailed["target"]["login"] == "bob" and mailed["object"] == {"type": "mail", "id": mail["id"]}
    down = next(e for e in history if e["action"] == "attachment.downloaded")
    assert down["actor"]["login"] == "bob" and down["object"] == {"type": "message_attachment", "id": att}
    live = [data["entry"]["action"] for channel, data in published if channel == "admin:audit"]
    assert {"message.sent", "mail.sent", "attachment.downloaded", "attachment.uploaded"} <= set(live)
    # чтение не создаёт записей
    before = len(audit(client, users))
    count = len(published)
    client.get(f"/chats/{chat}/messages", headers=users.h("bob"))
    client.get(f"/mail/messages/{mail['id']}", headers=users.h("bob"))
    client.get(f"/mail/threads/{mail['thread_id']}", headers=users.h("bob"))
    client.get("/notifications", headers=users.h("bob"))
    client.post("/notifications/read", json={"scope": f"chat:{chat}", "through": 10**6, "messages": [msg["id"]]},
                headers=users.h("bob"))
    assert len(audit(client, users)) == before
    assert not [d for c, d in published[count:] if c == "admin:audit"]


def test_project_events_carry_project_id(client, users, project):
    d = client.post(f"/projects/{project}/discussions", json={"name": "Тема"}, headers=users.h("boss")).json()["id"]
    client.post(f"/discussions/{d}/messages", data={"text": "ответ"}, headers=users.h("ann"))
    t = client.post(f"/projects/{project}/tasks", json={"name": "t", "assignee_ids": [users.ids["ann"]]},
                    headers=users.h("boss")).json()["id"]
    client.post(f"/tasks/{t}/status", json={"status": "paused"}, headers=users.h("boss"))
    entries = {e["action"]: e for e in audit(client, users)}
    assert entries["project.created"]["object"] == {"type": "project", "id": project}
    assert entries["project.member_added"]["project_id"] == project
    assert entries["discussion.created"]["object"] == {"type": "discussion", "id": d}
    assert entries["discussion.reply_added"]["project_id"] == project
    assert entries["task.created"]["object"] == {"type": "task", "id": t}
    assert entries["task.assignee_added"]["target"]["login"] == "ann"
    status = entries["task.status_changed"]
    assert status["detail"] == "paused" and status["project_id"] == project


def test_auth_events_and_admin_actions_are_logged(client, users):
    client.post("/auth/login", json={"login": "ann", "password": "wrong"})
    client.post("/auth/login", json={"login": "ghost", "password": "pw-typed-into-login"})
    client.post(f"/admin/users/{users.ids['eve']}/block", headers=users.h("admin"))
    history = audit(client, users)
    failed = [e for e in history if e["action"] == "auth.login_failed"]
    assert {(e["actor"] or {}).get("login") for e in failed} == {"ann", None}
    assert "ghost" not in json.dumps(history)
    blocked = next(e for e in history if e["action"] == "admin.user_blocked")
    assert blocked["actor"]["login"] == "admin" and blocked["target"]["login"] == "eve"
    assert "auth.login" in [e["action"] for e in history]


def test_feed_catch_up_after_pause_returns_missed_events(client, users):
    last = audit(client, users, limit=1)[0]["id"]
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    for _ in range(3):
        client.post(f"/chats/{chat}/messages", data={"text": "x"}, headers=users.h("ann"))
    missed = audit(client, users, after_id=last)
    assert [e["action"] for e in missed] == ["message.sent"] * 3
    assert [e["id"] for e in missed] == sorted(e["id"] for e in missed)          # по возрастанию, без пропусков
    page = client.get("/admin/audit", params={"after_id": last, "limit": 2}, headers=users.h("admin")).json()
    assert len(page["items"]) == 2 and page["has_more"] is True


def test_history_filters_combine(client, users):
    for who, peer in (("ann", "bob"), ("bob", "ann"), ("eve", "bob")):
        chat = client.post("/chats", json={"user_id": users.ids[peer]}, headers=users.h(who)).json()["id"]
        client.post(f"/chats/{chat}/messages", data={"text": "x"}, headers=users.h(who))
    client.post("/mail/messages", data={"to": [users.ids["bob"]], "subject": "s"}, headers=users.h("ann"))
    ann = users.ids["ann"]
    both = audit(client, users, user_id=ann, action="message.sent", **period())
    assert len(both) == 2                                    # ann как инициатор и как получатель
    assert all(e["action"] == "message.sent" for e in both)
    assert all(ann in ((e["actor"] or {}).get("id"), (e["target"] or {}).get("id")) for e in both)
    by_category = audit(client, users, user_id=ann, category="mail", **period())
    assert [e["action"] for e in by_category] == ["mail.sent"]
    assert audit(client, users, user_id=ann, action="message.sent", start="2020-01-01T00:00:00Z",
                 end="2020-01-02T00:00:00Z") == []
    assert client.get("/admin/audit", params={"action": "nope"}, headers=users.h("admin")).status_code == 400


def test_audit_storage_api_and_realtime_hold_no_secrets(client, users, project, published):
    secrets = ["СЕКРЕТ-ТЕКСТ-СООБЩЕНИЯ", "СЕКРЕТ-ТЕМА-ПИСЬМА", "СЕКРЕТ-ТЕЛО-ПИСЬМА", "секрет-файл.txt",
               "СЕКРЕТ-ТЕМА-ОБСУЖДЕНИЯ", "СЕКРЕТ-ОТВЕТ", "СЕКРЕТ-ЗАДАЧА", "СЕКРЕТ-ОПИСАНИЕ", "СЕКРЕТ-ЗАМЕЧАНИЕ",
               "temp-pass-1", "brand-new-9", "Bearer", "fake-storage", "/content"]
    chat = client.post("/chats", json={"user_id": users.ids["bob"]}, headers=users.h("ann")).json()["id"]
    msg = client.post(f"/chats/{chat}/messages", data={"text": secrets[0]},
                      files=[("files", (secrets[3], b"data", "text/plain"))], headers=users.h("ann")).json()
    client.get(msg["attachments"][0]["url"], headers=users.h("bob"))
    client.post("/mail/messages", data={"to": [users.ids["bob"]], "subject": secrets[1], "body": secrets[2]},
                files=[("files", (secrets[3], b"data", "text/plain"))], headers=users.h("ann"))
    d = client.post(f"/projects/{project}/discussions", json={"name": secrets[4]}, headers=users.h("boss")).json()["id"]
    client.post(f"/discussions/{d}/messages", data={"text": secrets[5]}, headers=users.h("ann"))
    t = client.post(f"/projects/{project}/tasks", json={"name": secrets[6], "description": secrets[7],
                    "assignee_ids": [users.ids["ann"]]}, headers=users.h("boss")).json()["id"]
    client.post(f"/tasks/{t}/notes", data={"text": secrets[8]}, files=[("files", (secrets[3], b"d", "text/plain"))],
                headers=users.h("ann"))
    client.post(f"/admin/users/{users.ids['eve']}/reset-password", json={"temporary_password": secrets[9]}, headers=users.h("admin"))
    h = login(client, "eve", secrets[9])
    client.post("/auth/change-password", json={"current_password": secrets[9], "new_password": secrets[10]}, headers=h)

    with SessionLocal() as db:
        rows = db.scalars(select(m.AuditLog)).all()
        stored = json.dumps([{c.name: str(getattr(r, c.name)) for c in m.AuditLog.__table__.columns} for r in rows],
                            ensure_ascii=False)
        hashes = [u.password_hash for u in db.scalars(select(m.User))]
    api_text = client.get("/admin/audit", params={"limit": 200}, headers=users.h("admin")).text
    live_text = json.dumps([d for c, d in published if c == "admin:audit"], ensure_ascii=False)
    assert len(rows) > 10 and "attachment.uploaded" in stored
    for text in (stored, api_text, live_text):
        for secret in secrets + hashes:
            assert secret not in text, secret
    # поля записи — только из разрешённого набора
    for e in json.loads(api_text)["items"]:
        assert set(e) == {"id", "created_at", "action", "category", "category_label", "label", "actor", "target",
                          "object", "project_id", "detail"}


def test_audit_token_only_for_admin(client, users):
    r = client.get("/admin/audit/token", headers=users.h("admin"))
    assert r.status_code == 200 and r.json()["channel"] == "admin:audit"
    assert client.get("/admin/audit/token", headers=users.h("ann")).status_code == 403
