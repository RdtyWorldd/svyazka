import pytest
from sqlalchemy.exc import IntegrityError

from app import models as m
from app.chats import service as chats
from app.errors import BadRequest, Conflict, Forbidden, NotFound
from app.projects import service as projects
from app.tasks import service as tasks
from app.users import service as users
from tests.conftest import make_user

pytestmark = pytest.mark.unit


# ---------- пользователи ----------
def test_block_user_sets_status_and_time(db):
    u = make_user(db, "ann")
    users.block_user(db, u.id)
    assert u.status == m.BLOCKED and u.blocked_at is not None
    users.unblock_user(db, u.id)
    assert u.status == m.ACTIVE and u.blocked_at is None


def test_block_manager_releases_only_active_projects(db):
    boss = make_user(db, "boss", m.MANAGER)
    active = m.Project(name="a", manager_id=boss.id)
    archived = m.Project(name="b", manager_id=boss.id, status=m.P_ARCHIVED)
    db.add_all([active, archived])
    db.commit()
    users.block_user(db, boss.id)
    assert active.manager_id is None
    assert archived.manager_id == boss.id


def test_block_executor_keeps_assignments(db):
    boss, ann = make_user(db, "boss", m.MANAGER), make_user(db, "ann")
    p = m.Project(name="p", manager_id=boss.id)
    db.add(p)
    db.flush()
    t = m.Task(project_id=p.id, name="t")
    db.add(t)
    db.flush()
    db.add(m.TaskAssignee(task_id=t.id, user_id=ann.id))
    db.commit()
    users.block_user(db, ann.id)
    assert db.get(m.TaskAssignee, (t.id, ann.id)) is not None


def test_create_user_validation(db):
    base = {"login": "x", "password": "p", "role": "executor", "first_name": "a", "last_name": "b"}
    users.create_user(db, dict(base))
    with pytest.raises(Conflict):
        users.create_user(db, dict(base))
    with pytest.raises(BadRequest):
        users.create_user(db, {**base, "login": "y", "role": "king"})


def test_get_user_not_found(db):
    with pytest.raises(NotFound):
        users.get_user(db, 999)


def test_first_admin_created_once(db):
    users.ensure_first_admin(db, "root", "pw")
    users.ensure_first_admin(db, "root2", "pw")
    assert [u.login for u in db.query(m.User).all()] == ["root"]


def test_login_service(db):
    users.create_user(db, {"login": "ann", "password": "pw", "role": "executor", "first_name": "a", "last_name": "b"})
    assert users.login(db, "ann", "pw")
    with pytest.raises(BadRequest):
        users.login(db, "ann", "wrong")
    with pytest.raises(BadRequest):
        users.login(db, "nobody", "pw")


# ---------- чаты ----------
def test_chat_pair_stored_ordered(db):
    a, b = make_user(db, "a"), make_user(db, "b")
    c1 = chats.get_or_create_chat(db, b, a.id)
    c2 = chats.get_or_create_chat(db, a, b.id)
    assert c1.id == c2.id
    assert c1.user_1_id < c1.user_2_id


def test_chat_constraints(db):
    a, b = make_user(db, "a"), make_user(db, "b")
    db.add(m.Chat(user_1_id=max(a.id, b.id), user_2_id=min(a.id, b.id)))   # нарушает CHECK user_1 < user_2
    with pytest.raises(IntegrityError):
        db.commit()


def test_chat_with_self_or_missing_user(db):
    a = make_user(db, "a")
    with pytest.raises(BadRequest):
        chats.get_or_create_chat(db, a, a.id)
    with pytest.raises(NotFound):
        chats.get_or_create_chat(db, a, 999)


def test_get_chat_hides_foreign_chat(db):
    a, b, c = make_user(db, "a"), make_user(db, "b"), make_user(db, "c")
    chat = chats.get_or_create_chat(db, a, b.id)
    with pytest.raises(NotFound):
        chats.get_chat_for(db, c, chat.id)


# ---------- проекты ----------
def test_discussion_name_unique_per_project_only(db):
    boss = make_user(db, "boss", m.MANAGER)
    p1, p2 = m.Project(name="1", manager_id=boss.id), m.Project(name="2", manager_id=boss.id)
    db.add_all([p1, p2])
    db.commit()
    projects.create_discussion(db, projects.Access(p1, True, False), "Общее")
    projects.create_discussion(db, projects.Access(p2, True, False), "Общее")     # другой проект — можно
    with pytest.raises(Conflict):
        projects.create_discussion(db, projects.Access(p1, True, False), "Общее")


def test_access_checks():
    p = m.Project(name="x", status=m.P_ARCHIVED)
    with pytest.raises(Forbidden):
        projects.require_manager(projects.Access(p, False, True))
    with pytest.raises(Forbidden):
        projects.require_participant(projects.Access(p, False, False))
    with pytest.raises(Conflict):
        projects.require_active(p)


def test_member_rules(db):
    boss, ann = make_user(db, "boss", m.MANAGER), make_user(db, "ann")
    adm, blocked = make_user(db, "adm", m.ADMIN), make_user(db, "bl", status=m.BLOCKED)
    p = projects.create_project(db, boss, "P", [ann.id])
    assert projects.member_ids(db, p.id) == [ann.id]
    for bad in (adm.id, blocked.id, 999):
        with pytest.raises(BadRequest):
            projects.add_member(db, p, bad)
    projects.add_member(db, p, ann.id)          # повторное добавление не дублирует
    assert projects.member_ids(db, p.id) == [ann.id]


def test_assign_manager_validation(db):
    boss, ann = make_user(db, "boss", m.MANAGER), make_user(db, "ann")
    p = m.Project(name="p")
    db.add(p)
    db.commit()
    with pytest.raises(BadRequest):
        projects.assign_manager(db, p, ann.id)
    projects.assign_manager(db, p, boss.id)
    assert p.manager_id == boss.id


# ---------- задачи ----------
def _setup(db, n_assignees=2):
    boss = make_user(db, "boss", m.MANAGER)
    execs = [make_user(db, f"e{i}") for i in range(n_assignees)]
    p = projects.create_project(db, boss, "P", [e.id for e in execs])
    a = projects.Access(p, True, False)
    t = tasks.create_task(db, a, "T", "", [e.id for e in execs])
    return boss, execs, p, t


def test_transition_table():
    allowed = tasks.MANAGER_TRANSITIONS
    assert (m.IN_REVIEW, m.IN_PROGRESS) in allowed
    assert all(src not in (m.COMPLETED, m.ARCHIVED) for src, _ in allowed)       # финальные состояния
    assert all(dst != m.COMPLETED for _, dst in allowed)                         # завершение только отчётом
    assert (m.IN_PROGRESS, m.IN_REVIEW) not in allowed                           # на проверку — только подтверждениями


def test_check_assignees(db):
    _, execs, p, _ = _setup(db)
    outsider = make_user(db, "out")
    other_manager = make_user(db, "other_manager", m.MANAGER)
    projects.add_member(db, p, other_manager.id)
    assert tasks.check_assignees(db, p.id, [execs[1].id, execs[0].id, execs[0].id]) == sorted(e.id for e in execs)
    with pytest.raises(BadRequest):
        tasks.check_assignees(db, p.id, [])
    with pytest.raises(BadRequest):
        tasks.check_assignees(db, p.id, [outsider.id])
    with pytest.raises(BadRequest, match="не может быть назначен исполнителем"):
        tasks.check_assignees(db, p.id, [other_manager.id])
    execs[0].status = m.BLOCKED
    with pytest.raises(BadRequest):
        tasks.check_assignees(db, p.id, [execs[0].id])


def test_ready_flow_service_level(db):
    boss, execs, p, t = _setup(db)
    a = projects.Access(p, False, True)
    tasks.set_ready(db, t, a, execs[0], True)
    assert t.status == m.IN_PROGRESS
    tasks.set_ready(db, t, a, execs[1], True)
    assert t.status == m.IN_REVIEW
    with pytest.raises(Conflict):                    # на проверке подтверждение менять нельзя
        tasks.set_ready(db, t, a, execs[1], False)


def test_set_ready_by_non_assignee_forbidden(db):
    boss, execs, p, t = _setup(db)
    stranger = make_user(db, "s")
    with pytest.raises(Forbidden):
        tasks.set_ready(db, t, projects.Access(p, False, True), stranger, True)


def test_return_to_work_clears_ready(db):
    boss, execs, p, t = _setup(db, 1)
    a_exec, a_boss = projects.Access(p, False, True), projects.Access(p, True, False)
    tasks.set_ready(db, t, a_exec, execs[0], True)
    tasks.change_status(db, t, a_boss, m.IN_PROGRESS)
    assert db.get(m.TaskAssignee, (t.id, execs[0].id)).ready_at is None


def test_complete_requires_review_and_text(db):
    from app.storage import FakeStorage
    boss, execs, p, t = _setup(db, 1)
    a_boss = projects.Access(p, True, False)
    with pytest.raises(Conflict):
        tasks.complete_task(db, FakeStorage(), t, a_boss, boss, "ok", [])
    tasks.set_ready(db, t, projects.Access(p, False, True), execs[0], True)
    with pytest.raises(BadRequest):
        tasks.complete_task(db, FakeStorage(), t, a_boss, boss, "  ", [])
    tasks.complete_task(db, FakeStorage(), t, a_boss, boss, "готово", [])
    assert t.status == m.COMPLETED


def test_create_task_without_manager_forbidden(db):
    boss, execs, p, t = _setup(db)
    p.manager_id = None
    with pytest.raises(Forbidden):
        tasks.create_task(db, projects.Access(p, False, False), "x", "", [execs[0].id])
