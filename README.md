# Связка

Корпоративная система взаимодействия команд: личные чаты, проекты с обсуждениями, задачи с подтверждением готовности.
Спецификация: [docs/svyazka.md](docs/svyazka.md). Почта: [docs/mail.md](docs/mail.md).

## Прототип backend (Python / FastAPI)

Модульный монолит: `router` (HTTP) → `service` (бизнес-правила) → SQLAlchemy-модели (`app/models.py`).

```
backend/app/
  main.py        приложение, обработка ошибок, создание таблиц и первого админа
  models.py      все таблицы по спецификации
  config.py      настройки из окружения / .env
  security.py    пароли (bcrypt) и JWT
  deps.py        текущий пользователь и проверка роли
  storage.py     MinIO (в тестах — FakeStorage)
  realtime.py    Centrifugo: токены и публикация событий
  attachments.py общий код вложений (5 таблиц)
  users/ chats/ projects/ tasks/ mail/   router.py + service.py
backend/tests/   pytest
```

### Запуск через Docker Compose

```bash
cp .env.example .env
docker compose up --build
```

- API и Swagger: http://localhost:8000/docs
- MinIO-консоль: http://localhost:9001 (minioadmin / minioadmin)
- Centrifugo (WebSocket): ws://localhost:8001/connection/websocket
- Первый администратор: `admin` / `admin123` (из `.env`)

### Запуск без Docker (SQLite, без MinIO и Centrifugo)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Вложения без MinIO работать не будут (остальное — будет).

### Тесты

```bash
cd backend
pytest                          # все тесты
pytest -m unit                  # только юнит-тесты (функции и сервисы)
pytest -m functional            # только сценарии через HTTP API
pytest --cov=app --cov-report=term-missing   # с покрытием
```

- `tests/unit/` — безопасность, вложения, Centrifugo/хранилище (с подменой сети), бизнес-правила сервисов на БД в памяти.
- `tests/functional/` — запросы к API через `TestClient`: права, видимость, состояния задач, блокировки, сквозной сценарий.
- Тесты идут на SQLite в памяти с `FakeStorage`; Docker, MinIO и Centrifugo не нужны. Не покрыт только класс `MinioStorage`.
- CI: `.github/workflows/tests.yml` запускает тесты на каждый pull request.

### Realtime

Сообщения и события пишутся в БД, затем публикуются в Centrifugo в каналы `chat:<id>`, `discussion:<id>`, `task:<id>`, `mail:<id>` (личный канал почты).
Клиент: `GET /realtime/token` → подключение; `GET /chats/{id}/token` (и аналоги для `discussions`, `tasks`) → подписка на канал.
Если Centrifugo недоступен, запрос всё равно успешен — историю можно прочитать по REST.

### Ограничения прототипа

Нет frontend, миграций (таблицы создаются `create_all`), отзыва JWT-сессий (заблокированный пользователь отсекается проверкой статуса на каждом запросе), пагинации списков, поиска.
