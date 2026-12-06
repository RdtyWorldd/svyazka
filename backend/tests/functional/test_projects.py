import pytest

pytestmark = pytest.mark.functional


def _task(client, users, project, assignees=("ann",), name="T"):
    r = client.post(f"/projects/{project}/tasks", json={"name": name, "assignee_ids": [users.ids[a] for a in assignees]},
                    headers=users.h("boss"))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_only_manager_creates_project(client, users):
    assert client.post("/projects", json={"name": "x"}, headers=users.h("ann")).status_code == 403


def test_visibility(client, users, project):
    assert client.get(f"/projects/{project}", headers=users.h("ann")).status_code == 200
    assert client.get(f"/projects/{project}", headers=users.h("eve")).status_code == 404   # чужой проект скрыт
    assert client.get("/projects", headers=users.h("eve")).json() == []
    assert len(client.get("/projects", headers=users.h("ann")).json()) == 1


def test_admin_sees_only_org_data(client, users, project):
    p = client.get(f"/projects/{project}", headers=users.h("admin")).json()
    assert "member_ids" not in p and p["name"] == "P"
    assert client.get(f"/projects/{project}/tasks", headers=users.h("admin")).status_code == 403
    assert client.get(f"/projects/{project}/discussions", headers=users.h("admin")).status_code == 403


def test_members_only_by_manager(client, users, project):
    eve = users.ids["eve"]
    assert client.post(f"/projects/{project}/members", json={"user_id": eve}, headers=users.h("ann")).status_code == 403
    assert client.post(f"/projects/{project}/members", json={"user_id": eve}, headers=users.h("admin")).status_code == 403
    assert client.post(f"/projects/{project}/members", json={"user_id": eve}, headers=users.h("boss")).status_code == 201


def test_project_roster_for_manager_and_members(client, users, project):
    url = f"/projects/{project}/members"
    manager = users.h("boss")
    participant = users.h("ann")
    assert client.get(url, headers=users.h("eve")).status_code == 404
    assert client.get(url, headers=users.h("admin")).status_code == 403
    response = client.get(url, headers=manager)
    assert response.status_code == 200
    roster = response.json()
    assert roster["manager"] == {"id": users.ids["boss"], "name": "Test Boss", "status": "active"}
    assert [member["id"] for member in roster["members"]] == [users.ids["ann"], users.ids["bob"]]
    assert client.get(url, headers=participant).json() == roster

    assert client.post(url, json={"user_id": users.ids["eve"]}, headers=manager).status_code == 201
    assert client.post(f"/admin/users/{users.ids['bob']}/block", headers=users.h("admin")).status_code == 200
    roster = client.get(url, headers=users.h("eve")).json()
    assert roster["members"] == [
        {"id": users.ids["ann"], "name": "Test Ann", "status": "active"},
        {"id": users.ids["bob"], "name": "Test Bob", "status": "blocked"},
        {"id": users.ids["eve"], "name": "Test Eve", "status": "active"},
    ]


def test_discussions(client, users, project):
    url = f"/projects/{project}/discussions"
    assert client.post(url, json={"name": "Общее"}, headers=users.h("ann")).status_code == 403
    d = client.post(url, json={"name": "Общее"}, headers=users.h("boss")).json()["id"]
    assert client.post(url, json={"name": "Общее"}, headers=users.h("boss")).status_code == 409
    r = client.post(f"/discussions/{d}/messages", data={"text": "hi"}, headers=users.h("ann"))
    assert r.status_code == 201
    messages = client.get(f"/discussions/{d}/messages", headers=users.h("bob")).json()
    assert [message["sender_name"] for message in messages] == ["Test Ann"]
    assert client.get(f"/discussions/{d}/messages", headers=users.h("eve")).status_code == 404
    client.post(f"/discussions/{d}/archive", headers=users.h("boss"))
    assert client.post(f"/discussions/{d}/messages", data={"text": "x"}, headers=users.h("ann")).status_code == 409


def test_discussion_attachments_include_older_files_and_require_membership(client, users, project):
    owner = users.h("boss")
    participant = users.h("ann")
    topics = f"/projects/{project}/discussions"
    topic_ids = [client.post(topics, json={"name": name}, headers=owner).json()["id"] for name in ("План", "Итоги")]
    current, other = (f"/discussions/{topic_id}" for topic_id in topic_ids)
    for path, name, mime_type in [
        (current, "plan.txt", "text/plain"),
        (current, "sample.mp3", "audio/mpeg"),
        (other, "summary.txt", "text/plain"),
    ]:
        response = client.post(f"{path}/messages", files={"files": (name, b"sample", mime_type)}, headers=participant)
        assert response.status_code == 201
        assert response.json()["text"] == ""

    assert client.post(f"{current}/archive", headers=owner).status_code == 200
    assert len(client.get(f"{current}/messages", params={"limit": 1}, headers=participant).json()) == 1
    response = client.get(f"{current}/attachments", headers=participant)
    assert response.status_code == 200
    files = response.json()
    assert [(a["file_name"], a["type"]) for a in files] == [("sample.mp3", "audio"), ("plan.txt", "document")]
    audio = client.get(files[0]["url"], headers=participant)
    assert audio.status_code == 200 and audio.content == b"sample"
    assert audio.headers["content-type"] == "audio/mpeg"
    assert client.get(f"{other}/attachments/{files[0]['id']}/content", headers=participant).status_code == 404
    assert client.get(f"{current}/attachments", headers=users.h("eve")).status_code == 404
    assert client.get(f"{current}/attachments", headers=users.h("admin")).status_code == 403
    assert client.delete(f"/projects/{project}/members/{users.ids['ann']}", headers=owner).status_code == 200
    assert client.get(files[0]["url"], headers=participant).status_code == 404


def test_archived_project_is_read_only(client, users, project):
    d = client.post(f"/projects/{project}/discussions", json={"name": "D"}, headers=users.h("boss")).json()["id"]
    t = _task(client, users, project)
    assert client.post(f"/projects/{project}/archive", headers=users.h("boss")).status_code == 200
    assert client.post(f"/discussions/{d}/messages", data={"text": "x"}, headers=users.h("ann")).status_code == 409
    assert client.post(f"/tasks/{t}/notes", data={"text": "x"}, headers=users.h("ann")).status_code == 409
    assert client.post(f"/projects/{project}/tasks", json={"name": "n", "assignee_ids": [users.ids["ann"]]},
                       headers=users.h("boss")).status_code == 409
    assert client.get(f"/tasks/{t}", headers=users.h("ann")).status_code == 200   # чтение работает
    assert client.get(f"/projects/{project}/members", headers=users.h("ann")).status_code == 200
    assert client.post(f"/projects/{project}/members", json={"user_id": users.ids["eve"]},
                       headers=users.h("boss")).status_code == 409


def test_block_manager_moves_project_to_system_manager(client, users, project):
    client.post(f"/admin/users/{users.ids['boss']}/block", headers=users.h("admin"))
    p = client.get(f"/projects/{project}", headers=users.h("ann")).json()
    assert p["manager_id"] is None and p["system_manager"] is True
    assert client.get(f"/projects/{project}/members", headers=users.h("ann")).json()["manager"] is None
    # участники работают, но создавать задачи некому
    d = client.post(f"/projects/{project}/discussions", json={"name": "x"}, headers=users.h("ann"))
    assert d.status_code == 403
    # админ назначает нового руководителя; заблокированного/исполнителя назначить нельзя
    url = f"/admin/projects/{project}/manager"
    assert client.put(url, json={"manager_id": users.ids["ann"]}, headers=users.h("admin")).status_code == 400
    assert client.put(url, json={"manager_id": users.ids["boss"]}, headers=users.h("admin")).status_code == 400
    assert client.put(url, json={"manager_id": users.ids["boss2"]}, headers=users.h("admin")).status_code == 200
    # после разблокировки старый менеджер руководство не получает
    client.post(f"/admin/users/{users.ids['boss']}/unblock", headers=users.h("admin"))
    assert client.get(f"/projects/{project}", headers=users.h("boss")).status_code == 404


def test_remove_member_rules(client, users, project):
    ann, bob = users.ids["ann"], users.ids["bob"]
    solo = _task(client, users, project, ("ann",), "solo")
    # единственного исполнителя исключить нельзя
    assert client.delete(f"/projects/{project}/members/{ann}", headers=users.h("boss")).status_code == 409
    # добавим bob -> теперь можно; ann снимается с задачи
    client.put(f"/tasks/{solo}/assignees", json={"assignee_ids": [ann, bob]}, headers=users.h("boss"))
    assert client.delete(f"/projects/{project}/members/{ann}", headers=users.h("boss")).status_code == 200
    t = client.get(f"/tasks/{solo}", headers=users.h("bob")).json()
    assert [a["user_id"] for a in t["assignees"]] == [bob]
