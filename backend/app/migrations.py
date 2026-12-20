"""Минимальная миграция для прототипа без Alembic.

create_all создаёт новые таблицы (user_sessions, audit_logs), но не добавляет столбцы
в существующую таблицу users. Эта функция добавляет недостающие столбцы при старте.
Тот же набор изменений в виде SQL: backend/migrations/001_admin.sql.
"""
from sqlalchemy import inspect, text

USER_COLUMNS = {
    "created_at": "TIMESTAMP NULL",
    "last_login_at": "TIMESTAMP NULL",
    "must_change_password": "BOOLEAN NOT NULL DEFAULT FALSE",
}


def upgrade(engine) -> list[str]:
    existing = {c["name"] for c in inspect(engine).get_columns("users")}
    added = []
    with engine.begin() as conn:
        for name, ddl in USER_COLUMNS.items():
            if name not in existing:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN {name} {ddl}"))
                added.append(name)
    return added
