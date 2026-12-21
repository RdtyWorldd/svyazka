import pytest

pytestmark = pytest.mark.functional


def send(client, users, frm, to, subject="Тема", body="Текст", files=None):
    r = client.post("/mail/messages", data={"to": [users.ids[t] for t in to], "subject": subject, "body": body},
                    files=files or [], headers=users.h(frm))
    assert r.status_code == 201, r.text
    return r.json()


def folder(client, users, who, name="inbox"):
    r = client.get(f"/mail/messages?folder={name}", headers=users.h(who))
    assert r.status_code == 200, r.text
    return r.json()


def unread(client, users, who):
    return client.get("/mail/unread-count", headers=users.h(who)).json()["unread"]


# ---------- отправка ----------
def test_send_goes_to_inbox_of_each_recipient_and_sent_of_author(client, users):
    msg = send(client, users, "ann", ["bob", "eve"])
    assert [x["id"] for x in folder(client, users, "bob")] == [msg["id"]]
    assert [x["id"] for x in folder(client, users, "eve")] == [msg["id"]]
    assert [x["id"] for x in folder(client, users, "ann", "sent")] == [msg["id"]]
    assert folder(client, users, "ann") == []                     # автор не получает своё письмо во входящие
    assert [r["id"] for r in msg["recipients"]] == sorted([users.ids["bob"], users.ids["eve"]])


def test_send_validation(client, users):
    h = users.h("ann")
    ok = {"to": [users.ids["bob"]], "subject": "s"}
    assert client.post("/mail/messages", data={**ok, "to": []}, headers=h).status_code == 400            # нет адресатов
    assert client.post("/mail/messages", data={**ok, "subject": "  "}, headers=h).status_code == 400    # нет темы
    assert client.post("/mail/messages", data={**ok, "to": [users.ids["ann"]]}, headers=h).status_code == 400  # себе
    assert client.post("/mail/messages", data={**ok, "to": [9999]}, headers=h).status_code == 400
    client.post(f"/admin/users/{users.ids['eve']}/block", headers=users.h("admin"))
    assert client.post("/mail/messages", data={**ok, "to": [users.ids["eve"]]}, headers=h).status_code == 400
    assert folder(client, users, "ann", "sent") == []                                                    # ничего не сохранилось


def test_requires_auth(client):
    assert client.get("/mail/folders").status_code == 401


def test_send_with_attachments(client, users):
    msg = send(client, users, "ann", ["bob"], files=[("files", ("a.pdf", b"%PDF", "application/pdf"))])
    assert msg["has_attachments"] and msg["attachments"][0]["file_name"] == "a.pdf"
    item = folder(client, users, "bob")[0]
    assert item["has_attachments"] is True
    assert client.get(f"/mail/messages/{msg['id']}", headers=users.h("bob")).json()["attachments"][0]["type"] == "document"


def test_admin_uses_mail_like_everyone_else(client, users):
    msg = send(client, users, "admin", ["ann"])
    assert client.get(f"/mail/messages/{msg['id']}", headers=users.h("ann")).status_code == 200
    stranger = send(client, users, "ann", ["bob"])
    assert client.get(f"/mail/messages/{stranger['id']}", headers=users.h("admin")).status_code == 404   # чужие письма админу не видны


# ---------- права и прочтение ----------
def test_stranger_has_no_access(client, users):
    msg = send(client, users, "ann", ["bob"])
    h = users.h("eve")
    for call in (lambda: client.get(f"/mail/messages/{msg['id']}", headers=h),
                 lambda: client.post(f"/mail/messages/{msg['id']}/archive", headers=h),
                 lambda: client.post(f"/mail/messages/{msg['id']}/star", headers=h),
                 lambda: client.post(f"/mail/messages/{msg['id']}/reply", data={"body": "x"}, headers=h),
                 lambda: client.get(f"/mail/threads/{msg['thread_id']}", headers=h)):
        assert call().status_code == 404


def test_read_status_is_per_recipient(client, users):
    msg = send(client, users, "ann", ["bob", "eve"])
    assert unread(client, users, "bob") == 1 and unread(client, users, "eve") == 1
    client.get(f"/mail/messages/{msg['id']}", headers=users.h("bob"))
    assert unread(client, users, "bob") == 0 and unread(client, users, "eve") == 1
    assert folder(client, users, "eve")[0]["is_read"] is False
    assert unread(client, users, "ann") == 0                                   # отправленное не считается


def test_mark_unread_again(client, users):
    msg = send(client, users, "ann", ["bob"])
    client.get(f"/mail/messages/{msg['id']}", headers=users.h("bob"))
    assert client.post(f"/mail/messages/{msg['id']}/unread", headers=users.h("bob")).status_code == 200
    assert unread(client, users, "bob") == 1
    assert client.post(f"/mail/messages/{msg['id']}/unread", headers=users.h("ann")).status_code == 409   # у автора нельзя


def test_blocked_user_cannot_use_mail(client, users):
    client.post(f"/admin/users/{users.ids['ann']}/block", headers=users.h("admin"))
    assert client.get("/mail/folders", headers=users.h("ann")).status_code == 403


# ---------- черновики ----------
def test_draft_lifecycle(client, users):
    h = users.h("ann")
    r = client.post("/mail/drafts", data={"to": [users.ids["bob"]], "subject": "Черновик", "body": "v1"},
                    files=[("files", ("a.txt", b"1", "text/plain"))], headers=h)
    assert r.status_code == 201
    d = r.json()
    assert d["status"] == "draft" and d["folder"] == "drafts" and d["has_attachments"]
    assert [x["id"] for x in folder(client, users, "ann", "drafts")] == [d["id"]]
    assert folder(client, users, "bob") == []                                    # получатель ничего не видит

    upd = client.put(f"/mail/drafts/{d['id']}", data={"to": [users.ids["bob"], users.ids["eve"]], "subject": "Новая", "body": "v2",
                                                      "remove_attachment_ids": [d["attachments"][0]["id"]]}, headers=h).json()
    assert upd["subject"] == "Новая" and len(upd["recipients"]) == 2 and upd["attachments"] == [] and not upd["has_attachments"]
    assert client.get(f"/mail/drafts/{d['id']}", headers=h).json()["body"] == "v2"

    sent = client.post(f"/mail/drafts/{d['id']}/send", headers=h)
    assert sent.status_code == 201 and sent.json()["id"] == d["id"]
    assert folder(client, users, "ann", "drafts") == []
    assert len(folder(client, users, "bob")) == 1 and len(folder(client, users, "eve")) == 1
    assert client.put(f"/mail/drafts/{d['id']}", data={"subject": "x"}, headers=h).status_code == 409   # уже отправлено


def test_draft_private_to_author_and_deletable(client, users):
    d = client.post("/mail/drafts", data={"subject": "секрет"}, headers=users.h("ann")).json()
    for call in (lambda: client.get(f"/mail/drafts/{d['id']}", headers=users.h("bob")),
                 lambda: client.put(f"/mail/drafts/{d['id']}", data={"subject": "x"}, headers=users.h("bob")),
                 lambda: client.delete(f"/mail/drafts/{d['id']}", headers=users.h("bob")),
                 lambda: client.post(f"/mail/drafts/{d['id']}/send", headers=users.h("bob"))):
        assert call().status_code == 404
    assert client.delete(f"/mail/drafts/{d['id']}", headers=users.h("ann")).status_code == 204
    assert folder(client, users, "ann", "drafts") == []


def test_draft_can_be_empty_but_cannot_be_sent_incomplete(client, users):
    d = client.post("/mail/drafts", headers=users.h("ann")).json()
    assert client.post(f"/mail/drafts/{d['id']}/send", headers=users.h("ann")).status_code == 400
    client.put(f"/mail/drafts/{d['id']}", data={"to": [users.ids["bob"]]}, headers=users.h("ann"))
    assert client.post(f"/mail/drafts/{d['id']}/send", headers=users.h("ann")).status_code == 400   # нет темы


# ---------- ответы и цепочки ----------
def test_reply_goes_to_sender_only_and_joins_thread(client, users):
    orig = send(client, users, "ann", ["bob", "eve"], subject="План")
    r = client.post(f"/mail/messages/{orig['id']}/reply", data={"body": "ок"}, headers=users.h("bob")).json()
    assert r["subject"] == "Re: План" and r["thread_id"] == orig["thread_id"] and r["parent_id"] == orig["id"]
    assert [x["id"] for x in r["recipients"]] == [users.ids["ann"]]
    assert folder(client, users, "eve")[0]["id"] == orig["id"] and len(folder(client, users, "eve")) == 1


def test_reply_all_includes_other_recipients_without_self(client, users):
    orig = send(client, users, "ann", ["bob", "eve"])
    r = client.post(f"/mail/messages/{orig['id']}/reply", data={"body": "всем", "reply_all": "true"}, headers=users.h("bob")).json()
    assert sorted(x["id"] for x in r["recipients"]) == sorted([users.ids["ann"], users.ids["eve"]])
    assert r["subject"] == "Re: Тема"
    again = client.post(f"/mail/messages/{r['id']}/reply", data={"body": "x"}, headers=users.h("ann")).json()
    assert again["subject"] == "Re: Тема"                                       # префикс не дублируется


def test_reply_to_own_message_goes_to_original_recipients(client, users):
    orig = send(client, users, "ann", ["bob"])
    r = client.post(f"/mail/messages/{orig['id']}/reply", data={"body": "дополнение"}, headers=users.h("ann")).json()
    assert [x["id"] for x in r["recipients"]] == [users.ids["bob"]]


def test_thread_shows_only_visible_messages(client, users):
    orig = send(client, users, "ann", ["bob", "eve"])
    r1 = client.post(f"/mail/messages/{orig['id']}/reply", data={"body": "только ann"}, headers=users.h("bob")).json()
    r2 = client.post(f"/mail/messages/{orig['id']}/reply", data={"body": "всем", "reply_all": "true"}, headers=users.h("eve")).json()
    tid = orig["thread_id"]
    ids = lambda who: [x["id"] for x in client.get(f"/mail/threads/{tid}", headers=users.h(who)).json()]
    assert ids("ann") == [orig["id"], r1["id"], r2["id"]]
    assert ids("bob") == [orig["id"], r1["id"], r2["id"]]                       # своё письмо и ответ всем
    assert ids("eve") == [orig["id"], r2["id"]]                                 # ответ bob→ann она не получала


def test_cannot_reply_to_draft_or_unseen_message(client, users):
    d = client.post("/mail/drafts", data={"to": [users.ids["bob"]], "subject": "x"}, headers=users.h("ann")).json()
    assert client.post(f"/mail/messages/{d['id']}/reply", data={"body": "x"}, headers=users.h("ann")).status_code == 404


def test_reply_to_blocked_sender_rejected(client, users):
    orig = send(client, users, "ann", ["bob"])
    client.post(f"/admin/users/{users.ids['ann']}/block", headers=users.h("admin"))
    assert client.post(f"/mail/messages/{orig['id']}/reply", data={"body": "x"}, headers=users.h("bob")).status_code == 400


# ---------- пересылка ----------
def test_forward_with_selected_attachments(client, users):
    orig = send(client, users, "ann", ["bob"], subject="Отчёт", body="Смотри файлы",
                files=[("files", ("a.txt", b"1", "text/plain")), ("files", ("b.txt", b"2", "text/plain"))])
    keep = orig["attachments"][1]["id"]
    r = client.post(f"/mail/messages/{orig['id']}/forward",
                    data={"to": [users.ids["eve"]], "comment": "Для тебя", "attachment_ids": [keep]}, headers=users.h("bob"))
    assert r.status_code == 201
    fwd = r.json()
    assert fwd["subject"] == "Fwd: Отчёт" and fwd["kind"] == "forward" and fwd["thread_id"] != orig["thread_id"]
    assert "Для тебя" in fwd["body"] and "Смотри файлы" in fwd["body"] and "Пересланное письмо" in fwd["body"]
    assert [a["file_name"] for a in fwd["attachments"]] == ["b.txt"]
    got = client.get(f"/mail/messages/{fwd['id']}", headers=users.h("eve")).json()
    assert got["sender"]["id"] == users.ids["bob"]
    assert client.get(f"/mail/messages/{orig['id']}", headers=users.h("eve")).status_code == 404   # оригинал eve не получает


def test_forward_validation(client, users):
    orig = send(client, users, "ann", ["bob"])
    h = users.h("bob")
    assert client.post(f"/mail/messages/{orig['id']}/forward", data={"to": []}, headers=h).status_code == 400
    assert client.post(f"/mail/messages/{orig['id']}/forward", data={"to": [users.ids["eve"]], "attachment_ids": [999]},
                       headers=h).status_code == 400
    assert client.post(f"/mail/messages/{orig['id']}/forward", data={"to": [users.ids["eve"]]}, headers=users.h("eve")).status_code == 404


# ---------- архив, корзина, избранное ----------
def test_archive_and_return_to_original_folder(client, users):
    msg = send(client, users, "ann", ["bob"])
    assert client.post(f"/mail/messages/{msg['id']}/archive", headers=users.h("bob")).status_code == 200
    assert folder(client, users, "bob") == [] and len(folder(client, users, "bob", "archive")) == 1
    assert len(folder(client, users, "ann", "sent")) == 1                       # у автора ничего не изменилось
    client.post(f"/mail/messages/{msg['id']}/unarchive", headers=users.h("bob"))
    assert len(folder(client, users, "bob")) == 1
    client.post(f"/mail/messages/{msg['id']}/archive", headers=users.h("ann"))
    client.post(f"/mail/messages/{msg['id']}/unarchive", headers=users.h("ann"))
    assert len(folder(client, users, "ann", "sent")) == 1
    assert client.post(f"/mail/messages/{msg['id']}/unarchive", headers=users.h("ann")).status_code == 409


def test_unread_counter_ignores_archive_and_trash(client, users):
    a, b = send(client, users, "ann", ["bob"]), send(client, users, "ann", ["bob"])
    assert unread(client, users, "bob") == 2
    client.post(f"/mail/messages/{a['id']}/archive", headers=users.h("bob"))
    client.post(f"/mail/messages/{b['id']}/trash", headers=users.h("bob"))
    assert unread(client, users, "bob") == 0
    client.post(f"/mail/messages/{b['id']}/restore", headers=users.h("bob"))
    assert unread(client, users, "bob") == 1


def test_trash_restores_to_origin_folder(client, users):
    msg = send(client, users, "ann", ["bob"])
    mid = msg["id"]
    client.post(f"/mail/messages/{mid}/trash", headers=users.h("ann"))
    assert folder(client, users, "ann", "sent") == [] and len(folder(client, users, "ann", "trash")) == 1
    client.post(f"/mail/messages/{mid}/restore", headers=users.h("ann"))
    assert len(folder(client, users, "ann", "sent")) == 1
    # из архива в корзину и обратно — возвращается в архив
    client.post(f"/mail/messages/{mid}/archive", headers=users.h("bob"))
    client.post(f"/mail/messages/{mid}/trash", headers=users.h("bob"))
    client.post(f"/mail/messages/{mid}/restore", headers=users.h("bob"))
    assert len(folder(client, users, "bob", "archive")) == 1
    client.post(f"/mail/messages/{mid}/unarchive", headers=users.h("bob"))
    assert len(folder(client, users, "bob")) == 1                               # и из архива — во «Входящие»


def test_folder_transition_errors(client, users):
    mid = send(client, users, "ann", ["bob"])["id"]
    h = users.h("bob")
    assert client.post(f"/mail/messages/{mid}/restore", headers=h).status_code == 409
    client.post(f"/mail/messages/{mid}/trash", headers=h)
    assert client.post(f"/mail/messages/{mid}/trash", headers=h).status_code == 409
    assert client.post(f"/mail/messages/{mid}/archive", headers=h).status_code == 409        # из корзины сразу в архив нельзя


def test_folder_actions_are_personal(client, users):
    mid = send(client, users, "ann", ["bob"])["id"]
    client.post(f"/mail/messages/{mid}/trash", headers=users.h("bob"))
    client.post(f"/mail/messages/{mid}/star", headers=users.h("bob"))
    assert len(folder(client, users, "ann", "sent")) == 1
    assert folder(client, users, "ann", "starred") == []
    assert client.get(f"/mail/messages/{mid}", headers=users.h("ann")).json()["is_starred"] is False


def test_starred_section(client, users):
    a, b, c = (send(client, users, "ann", ["bob"], subject=s)["id"] for s in "abc")
    h = users.h("bob")
    client.post(f"/mail/messages/{a}/star", headers=h)
    client.post(f"/mail/messages/{b}/star", headers=h)
    client.post(f"/mail/messages/{b}/archive", headers=h)                       # избранное в архиве остаётся в «Избранном»
    client.post(f"/mail/messages/{a}/star", headers=users.h("ann"))             # своя отметка у автора, в «Отправленных»
    assert sorted(x["id"] for x in folder(client, users, "bob", "starred")) == sorted([a, b])
    assert [x["folder"] for x in folder(client, users, "bob", "starred") if x["id"] == b] == ["archive"]
    assert len(folder(client, users, "bob")) == 2                               # a и c; отметка не перемещает письмо
    client.delete(f"/mail/messages/{a}/star", headers=h)
    assert [x["id"] for x in folder(client, users, "bob", "starred")] == [b]
    assert [x["id"] for x in folder(client, users, "ann", "starred")] == [a]
    client.post(f"/mail/messages/{b}/trash", headers=h)                         # из корзины в избранное не попадает
    assert folder(client, users, "bob", "starred") == []


def test_folders_summary(client, users):
    a = send(client, users, "ann", ["bob"])["id"]
    send(client, users, "ann", ["bob"])
    client.post("/mail/drafts", data={"subject": "d"}, headers=users.h("bob"))
    client.post(f"/mail/messages/{a}/star", headers=users.h("bob"))
    s = client.get("/mail/folders", headers=users.h("bob")).json()
    assert s["inbox"] == {"total": 2, "unread": 2} and s["drafts"]["total"] == 1 and s["starred"]["total"] == 1
    assert s["sent"]["total"] == 0 and s["archive"]["total"] == 0 and s["trash"]["total"] == 0


def test_unknown_folder(client, users):
    assert client.get("/mail/messages?folder=nope", headers=users.h("ann")).status_code == 400


def test_pagination(client, users):
    for i in range(5):
        send(client, users, "ann", ["bob"], subject=f"m{i}")
    page = client.get("/mail/messages?folder=inbox&limit=2&offset=1", headers=users.h("bob")).json()
    assert [x["subject"] for x in page] == ["m3", "m2"]                         # новые сверху


# ---------- поиск ----------
def test_search_by_text_is_case_insensitive_for_cyrillic(client, users):
    send(client, users, "ann", ["bob"], subject="Отчёт за квартал", body="цифры")
    send(client, users, "ann", ["bob"], subject="Обед", body="Квартальный ОТЧЁТ приложен")
    send(client, users, "ann", ["bob"], subject="Другое", body="ничего")
    found = client.get("/mail/search", params={"q": "отчёт"}, headers=users.h("bob")).json()
    assert sorted(x["subject"] for x in found) == ["Обед", "Отчёт за квартал"]


def test_search_filters(client, users):
    send(client, users, "ann", ["bob"], subject="от ann", files=[("files", ("a.txt", b"1", "text/plain"))])
    second = send(client, users, "eve", ["bob"], subject="от eve")
    client.get(f"/mail/messages/{second['id']}", headers=users.h("bob"))
    h = users.h("bob")
    s = lambda **p: sorted(x["subject"] for x in client.get("/mail/search", params=p, headers=h).json())
    assert s() == ["от ann", "от eve"]
    assert s(sender_id=users.ids["ann"]) == ["от ann"]
    assert s(is_read="true") == ["от eve"] and s(is_read="false") == ["от ann"]
    assert s(has_attachments="true") == ["от ann"] and s(has_attachments="false") == ["от eve"]
    assert s(date_from="2999-01-01") == [] and s(date_to="2000-01-01") == []
    assert s(date_from="2000-01-01", date_to="2999-01-01") == ["от ann", "от eve"]
    assert s(q="eve", sender_id=users.ids["eve"]) == ["от eve"]


def test_search_covers_only_own_non_trashed_messages(client, users):
    mine = send(client, users, "ann", ["bob"], subject="секрет проекта")["id"]
    send(client, users, "ann", ["eve"], subject="секрет проекта 2")
    found = client.get("/mail/search", params={"q": "секрет"}, headers=users.h("bob")).json()
    assert [x["id"] for x in found] == [mine]
    client.post(f"/mail/messages/{mine}/trash", headers=users.h("bob"))
    assert client.get("/mail/search", params={"q": "секрет"}, headers=users.h("bob")).json() == []


# ---------- realtime ----------
def test_mail_channel_token_is_personal(client, users):
    r = client.get("/mail/token", headers=users.h("ann")).json()
    assert r["channel"] == f"mail:{users.ids['ann']}" and r["token"]


def test_new_mail_event_published_to_each_recipient(client, users, monkeypatch):
    from app import realtime
    events = []
    monkeypatch.setattr(realtime, "publish", lambda ch, data: events.append((ch, data)))
    message = send(client, users, "ann", ["bob", "eve"], subject="Привет")
    mail_events = [(ch, data) for ch, data in events if ch.startswith("mail:")]
    assert sorted(ch for ch, _ in mail_events) == sorted([f"mail:{users.ids['bob']}", f"mail:{users.ids['eve']}"])
    assert all(d["event"] == "new_mail" and d["unread"] == 1 and d["subject"] == "Привет" for _, d in mail_events)

    audit_events = [data["entry"] for ch, data in events if ch == "admin:audit" and data["event"] == "audit"]
    assert sorted(entry["target"]["id"] for entry in audit_events) == sorted([users.ids["bob"], users.ids["eve"]])
    assert all(entry["action"] == "mail.sent" and entry["actor"]["id"] == users.ids["ann"]
               and entry["object"] == {"type": "mail", "id": message["id"]} for entry in audit_events)


def test_mail_list_recipients(client, users):
    h = users.h("ann")
    msg = send(client, users, "ann", ["eve", "bob"], subject="План")
    single = send(client, users, "ann", ["bob"])
    assert [r["recipients"] for r in folder(client, users, "ann", "sent")] == [
        single["recipients"], msg["recipients"]]
    assert folder(client, users, "eve")[0]["recipients"] == msg["recipients"]
    assert unread(client, users, "eve") == 1
    assert client.get("/mail/search?q=план", headers=h).json()[0]["recipients"] == msg["recipients"]
    d = client.post("/mail/drafts", headers=h).json()
    assert folder(client, users, "ann", "drafts")[0]["recipients"] == []
    client.put(f"/mail/drafts/{d['id']}", data={"to": [users.ids["bob"]]}, headers=h)
    assert folder(client, users, "ann", "drafts")[0]["recipients"] == single["recipients"]


def test_mail_attachment_access(client, users):
    h = users.h("ann")
    draft = client.post("/mail/drafts", headers=h, data={"to": [users.ids["bob"]], "subject": "План"},
                        files={"files": ("test.txt", b"private", "text/plain")}).json()
    url = draft["attachments"][0]["url"]
    assert client.get(url, headers=h).content == b"private"
    assert client.get(url, headers=users.h("bob")).status_code == 404
    client.post(f"/mail/drafts/{draft['id']}/send", headers=h)
    assert client.get(url, headers=users.h("bob")).content == b"private"
    assert client.get(url, headers=users.h("admin")).status_code == 404
    assert client.get(url).status_code == 401
