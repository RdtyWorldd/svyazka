-- Раздел «Администрирование»: сессии, журнал активности, новые поля пользователя.
-- PostgreSQL. При запуске backend те же изменения применяются автоматически
-- (create_all + app/migrations.py), этот файл нужен для ручного применения и проверки.

ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at TIMESTAMP NULL;            -- NULL у записей до миграции
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP NULL;         -- NULL = ещё не входил
ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS user_sessions (
    id            SERIAL PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id),
    created_at    TIMESTAMP NOT NULL,
    last_seen_at  TIMESTAMP NOT NULL,
    expires_at    TIMESTAMP NOT NULL,
    revoked_at    TIMESTAMP NULL,
    revoke_reason VARCHAR NULL,          -- logout | admin | blocked | password
    user_agent    VARCHAR NULL,
    ip            VARCHAR NULL
);
CREATE INDEX IF NOT EXISTS ix_user_sessions_user_id ON user_sessions (user_id);

-- Журнал хранится бессрочно, автоматической очистки нет.
CREATE TABLE IF NOT EXISTS audit_logs (
    id             SERIAL PRIMARY KEY,
    created_at     TIMESTAMP NOT NULL,
    action         VARCHAR NOT NULL,
    actor_id       INTEGER NULL REFERENCES users(id),
    actor_login    VARCHAR NULL,
    target_user_id INTEGER NULL REFERENCES users(id),
    target_login   VARCHAR NULL,
    object_type    VARCHAR NULL,
    object_id      INTEGER NULL,
    project_id     INTEGER NULL,
    detail         VARCHAR NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_logs_created_at ON audit_logs (created_at);
CREATE INDEX IF NOT EXISTS ix_audit_logs_action ON audit_logs (action);
CREATE INDEX IF NOT EXISTS ix_audit_logs_actor_id ON audit_logs (actor_id);
CREATE INDEX IF NOT EXISTS ix_audit_logs_target_user_id ON audit_logs (target_user_id);
CREATE INDEX IF NOT EXISTS ix_audit_logs_project_id ON audit_logs (project_id);

-- Старые JWT без идентификатора сессии больше не принимаются: после обновления всем нужно войти заново.
