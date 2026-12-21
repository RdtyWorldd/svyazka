"""Сквозной сценарий: от создания пользователей до завершения задачи."""
import pytest

pytestmark = pytest.mark.functional


def test_full_team_workflow(client, users):
    admin, boss, ann, bob = users.h("admin"), users.h("boss"), users.h("ann"), users.h("bob")
    ids = users.ids

    # менеджер создаёт проект, обсуждение и задачу на двоих
    project = client.post("/projects", json={"name": "Сайт", "member_ids": [ids["ann"], ids["bob"]]}, headers=boss).json()["id"]
    disc = client.post(f"/projects/{project}/discussions", json={"name": "Общее"}, headers=boss).json()["id"]
    task = client.post(f"/projects/{project}/tasks", headers=boss,
                       json={"name": "Вёрстка", "description": "главная", "assignee_ids": [ids["ann"], ids["bob"]]}).json()["id"]

    # общение: обсуждение и личный чат
    client.post(f"/discussions/{disc}/messages", data={"text": "Начали"}, headers=ann)
    chat = client.post("/chats", json={"user_id": ids["bob"]}, headers=ann).json()["id"]
    client.post(f"/chats/{chat}/messages", data={"text": "Привет"}, files=[("files", ("a.png", b"1", "image/png"))], headers=ann)
    assert client.get(f"/chats/{chat}/messages", headers=bob).json()[0]["text"] == "Привет"

    # работа над задачей: замечание, комментарий менеджера
    note = client.post(f"/tasks/{task}/notes", data={"text": "Готов макет"}, headers=ann).json()["id"]
    client.post(f"/notes/{note}/comments", data={"text": "Принято"}, headers=boss)

    # оба подтверждают -> на проверку; менеджер возвращает, снова подтверждают, принимает
    client.post(f"/tasks/{task}/ready", headers=ann)
    assert client.post(f"/tasks/{task}/ready", headers=bob).json()["status"] == "in_review"
    assert client.post(f"/tasks/{task}/status", json={"status": "in_progress"}, headers=boss).json()["status"] == "in_progress"
    client.post(f"/tasks/{task}/ready", headers=ann)
    client.post(f"/tasks/{task}/ready", headers=bob)
    report = client.post(f"/tasks/{task}/report", data={"text": "Сдано"}, headers=boss)
    assert report.status_code == 201
    assert client.get(f"/tasks/{task}", headers=bob).json()["status"] == "completed"

    # проект архивируется; всё читается, но не меняется
    assert client.post(f"/projects/{project}/archive", headers=boss).status_code == 200
    assert client.post(f"/discussions/{disc}/messages", data={"text": "x"}, headers=ann).status_code == 409
    assert client.get(f"/tasks/{task}/notes", headers=ann).status_code == 200

    # администратор видит проект, но не его содержимое
    assert client.get(f"/projects/{project}", headers=admin).json()["status"] == "archived"
    assert client.get(f"/projects/{project}/tasks", headers=admin).status_code == 403
