import pytest

from tests.functional.test_projects import _task

pytestmark = pytest.mark.functional


def ready(client, users, t, who):
    return client.post(f"/tasks/{t}/ready", headers=users.h(who))


def test_task_needs_assignee_from_project(client, users, project):
    url = f"/projects/{project}/tasks"
    assert client.post(url, json={"name": "t", "assignee_ids": []}, headers=users.h("boss")).status_code == 400
    assert client.post(url, json={"name": "t", "assignee_ids": [users.ids["eve"]]}, headers=users.h("boss")).status_code == 400
    assert client.post(url, json={"name": "t", "assignee_ids": [users.ids["ann"]]}, headers=users.h("ann")).status_code == 403


def test_task_description_attachments_require_project_access_and_match_task(client, users, project):
    response = client.post(
        f"/projects/{project}/tasks/with-attachments",
        data={
            "name": "Подготовить отчёт",
            "description": "Собрать данные",
            "assignee_ids": [users.ids["ann"], users.ids["bob"]],
        },
        files=[("files", ("данные.csv", b"a,b", "text/csv"))],
        headers=users.h("boss"),
    )
    assert response.status_code == 201
    task = response.json()
    assert [a["name"] for a in task["assignees"]] == ["Test Ann", "Test Bob"]
    attachment, = task["attachments"]
    assert client.get(f"/tasks/{task['id']}", headers=users.h("ann")).json()["attachments"] == [attachment]
    downloaded = client.get(attachment["download_url"], headers=users.h("bob"))
    assert downloaded.status_code == 200 and downloaded.content == b"a,b"
    assert client.get(attachment["url"]).status_code == 401
    assert client.get(attachment["url"], headers=users.h("eve")).status_code == 404
    other = _task(client, users, project)
    wrong_task = f"/tasks/{other}/attachments/description/{attachment['id']}/content"
    assert client.get(wrong_task, headers=users.h("ann")).status_code == 404
    assert client.get(f"/tasks/{other}", headers=users.h("ann")).json()["attachments"] == []


def test_all_ready_moves_to_review(client, users, project):
    t = _task(client, users, project, ("ann", "bob"))
    assert client.get(f"/tasks/{t}", headers=users.h("ann")).json()["status"] == "in_progress"
    assert ready(client, users, t, "ann").json()["status"] == "in_progress"
    assert ready(client, users, t, "eve").status_code == 404            # не участник проекта
    assert ready(client, users, t, "boss").status_code == 403           # менеджер не исполнитель
    assert ready(client, users, t, "bob").json()["status"] == "in_review"


def test_revoke_ready(client, users, project):
    t = _task(client, users, project, ("ann", "bob"))
    ready(client, users, t, "ann")
    r = client.delete(f"/tasks/{t}/ready", headers=users.h("ann")).json()
    assert not any(a["ready"] for a in r["assignees"])


def test_return_resets_confirmations(client, users, project):
    t = _task(client, users, project, ("ann",))
    ready(client, users, t, "ann")
    r = client.post(f"/tasks/{t}/status", json={"status": "in_progress"}, headers=users.h("boss")).json()
    assert r["status"] == "in_progress" and not r["assignees"][0]["ready"]
    # исполнитель менять статус не может
    assert client.post(f"/tasks/{t}/status", json={"status": "paused"}, headers=users.h("ann")).status_code == 403


def test_assignees_change_rules(client, users, project):
    ann, bob = users.ids["ann"], users.ids["bob"]
    t = _task(client, users, project, ("ann", "bob"))
    ready(client, users, t, "ann")
    r = client.put(f"/tasks/{t}/assignees", json={"assignee_ids": [ann]}, headers=users.h("boss")).json()
    assert not r["assignees"][0]["ready"]                                   # сброс при смене состава
    assert client.put(f"/tasks/{t}/assignees", json={"assignee_ids": []}, headers=users.h("boss")).status_code == 400
    ready(client, users, t, "ann")                                          # единственный -> на проверку
    assert client.put(f"/tasks/{t}/assignees", json={"assignee_ids": [ann, bob]}, headers=users.h("boss")).status_code == 409


def test_removing_member_returns_review_task_to_work(client, users, project):
    ann, bob = users.ids["ann"], users.ids["bob"]
    t = _task(client, users, project, ("ann", "bob"))
    ready(client, users, t, "ann")
    ready(client, users, t, "bob")
    assert client.get(f"/tasks/{t}", headers=users.h("ann")).json()["status"] == "in_review"
    assert client.delete(f"/projects/{project}/members/{bob}", headers=users.h("boss")).status_code == 200
    r = client.get(f"/tasks/{t}", headers=users.h("ann")).json()
    assert r["status"] == "in_progress" and not r["assignees"][0]["ready"]


def test_blocked_assignee_keeps_confirmation_and_review_can_finish(client, users, project):
    t = _task(client, users, project, ("ann", "bob"))
    ready(client, users, t, "ann")
    client.post(f"/admin/users/{users.ids['ann']}/block", headers=users.h("admin"))
    r = client.get(f"/tasks/{t}", headers=users.h("bob")).json()
    assert r["assignees"][0]["ready"] and r["assignees"][0]["blocked"]      # подтверждение сохранено
    assert ready(client, users, t, "bob").json()["status"] == "in_review"
    rep = client.post(f"/tasks/{t}/report", data={"text": "ок"}, headers=users.h("boss"))
    assert rep.status_code == 201


def test_pause_and_resume_and_archive(client, users, project):
    t = _task(client, users, project)
    s = lambda st: client.post(f"/tasks/{t}/status", json={"status": st}, headers=users.h("boss"))
    assert s("paused").json()["status"] == "paused"
    assert ready(client, users, t, "ann").status_code == 409               # на паузе не подтверждают
    assert s("in_progress").json()["status"] == "in_progress"
    assert s("completed").status_code == 409                               # завершение только через отчёт
    assert s("archived").json()["status"] == "archived"
    assert s("in_progress").status_code == 409                             # восстановления нет


def test_report_completes_task_and_makes_it_final(client, users, project):
    t = _task(client, users, project)
    assert client.post(f"/tasks/{t}/report", data={"text": "x"}, headers=users.h("boss")).status_code == 409  # не на проверке
    ready(client, users, t, "ann")
    assert client.post(f"/tasks/{t}/report", data={"text": " "}, headers=users.h("boss")).status_code == 400
    assert client.post(f"/tasks/{t}/report", data={"text": "x"}, headers=users.h("ann")).status_code == 403
    r = client.post(f"/tasks/{t}/report", data={"text": "Готово"}, files=[("files", ("r.pdf", b"%PDF", "application/pdf"))],
                    headers=users.h("boss"))
    assert r.status_code == 201
    report = r.json()
    attachment, = report["attachments"]
    assert attachment["type"] == "document"
    assert client.get(attachment["download_url"], headers=users.h("bob")).content == b"%PDF"
    assert report["manager_name"] == "Test Boss"
    assert client.get(f"/tasks/{t}", headers=users.h("ann")).json()["status"] == "completed"
    for st in ("archived", "in_progress"):
        assert client.post(f"/tasks/{t}/status", json={"status": st}, headers=users.h("boss")).status_code == 409
    assert client.post(f"/tasks/{t}/notes", data={"text": "x"}, headers=users.h("ann")).status_code == 409
    assert client.get(f"/tasks/{t}/report", headers=users.h("bob")).json()["text"] == "Готово"


def test_notes_and_comments_permissions(client, users, project):
    t = _task(client, users, project, ("ann",))
    n = client.post(f"/tasks/{t}/notes", data={"text": "прогресс"},
                    files=[("files", ("s.png", b"1", "image/png"))], headers=users.h("ann"))
    assert n.status_code == 201
    note_id = n.json()["id"]
    # bob - участник проекта, но не исполнитель: читает, но не пишет
    assert client.get(f"/tasks/{t}/notes", headers=users.h("bob")).status_code == 200
    assert client.post(f"/tasks/{t}/notes", data={"text": "x"}, headers=users.h("bob")).status_code == 403
    assert client.post(f"/notes/{note_id}/comments", data={"text": "x"}, headers=users.h("bob")).status_code == 403
    # менеджер комментирует
    comment = client.post(f"/notes/{note_id}/comments", data={"text": "ок"},
                          files=[("files", ("c.txt", b"message", "text/plain"))], headers=users.h("boss"))
    assert comment.status_code == 201
    note, = client.get(f"/tasks/{t}/notes", headers=users.h("ann")).json()
    saved_comment, = note["comments"]
    photo, = note["attachments"]
    assert saved_comment["text"] == "ок"
    assert photo["type"] == "photo"
    assert note["sender_name"] == "Test Ann"
    assert saved_comment["sender_name"] == "Test Boss"
    assert client.get(photo["url"], headers=users.h("bob")).content == b"1"
    assert client.get(comment.json()["attachments"][0]["download_url"], headers=users.h("bob")).content == b"message"
    # чужой проект - не видно
    assert client.get(f"/tasks/{t}/notes", headers=users.h("eve")).status_code == 404


def test_notes_on_review_keep_confirmations(client, users, project):
    t = _task(client, users, project, ("ann",))
    ready(client, users, t, "ann")                                          # -> in_review
    assert client.post(f"/tasks/{t}/notes", data={"text": "доп. материал"}, headers=users.h("ann")).status_code == 201
    r = client.get(f"/tasks/{t}", headers=users.h("ann")).json()
    assert r["status"] == "in_review" and r["assignees"][0]["ready"]
