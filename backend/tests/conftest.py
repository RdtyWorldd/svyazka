import os

os.environ["DATABASE_URL"] = "sqlite://"   # in-memory, до импорта приложения
os.environ["SECRET_KEY"] = "test-secret-key-for-tests-0123456789abcdef"
os.environ["CENTRIFUGO_SECRET"] = "test-centrifugo-secret-0123456789abcdef"
os.environ["BCRYPT_ROUNDS"] = "4"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from app import models as m
from app.db import Base, SessionLocal, engine, get_db
from app.main import app
from app.security import hash_password
from app.storage import FakeStorage, get_storage

fake = FakeStorage()


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    fake.files.clear()
    app.dependency_overrides[get_storage] = lambda: fake
    yield


@pytest.fixture
def client():
    return TestClient(app)   # без `with`, чтобы не запускать lifespan (MinIO)


class Users:
    """Помощник: создаёт пользователей и выдаёт заголовки авторизации."""
    def __init__(self, client):
        self.client = client
        self.ids, self.headers = {}, {}

    def add(self, login, role=m.EXECUTOR):
        with SessionLocal() as db:
            u = m.User(login=login, password_hash=hash_password("pw"), role=role,
                       first_name=login.title(), last_name="Test")
            db.add(u)
            db.commit()
            self.ids[login] = u.id
        token = self.client.post("/auth/login", json={"login": login, "password": "pw"}).json()["access_token"]
        self.headers[login] = {"Authorization": f"Bearer {token}"}
        return self

    def h(self, login):
        return self.headers[login]


@pytest.fixture
def users(client):
    u = Users(client)
    for login, role in [("admin", m.ADMIN), ("boss", m.MANAGER), ("boss2", m.MANAGER),
                        ("ann", m.EXECUTOR), ("bob", m.EXECUTOR), ("eve", m.EXECUTOR)]:
        u.add(login, role)
    return u


@pytest.fixture
def project(client, users):
    """Проект менеджера boss с участниками ann и bob."""
    r = client.post("/projects", json={"name": "P", "member_ids": [users.ids["ann"], users.ids["bob"]]}, headers=users.h("boss"))
    assert r.status_code == 201
    return r.json()["id"]


@pytest.fixture
def db():
    """Сессия БД для юнит-тестов сервисов (без HTTP)."""
    with SessionLocal() as session:
        yield session


def make_user(db, login, role=m.EXECUTOR, status=m.ACTIVE):
    u = m.User(login=login, password_hash="x", role=role, status=status, first_name=login, last_name="T")
    db.add(u)
    db.commit()
    return u
