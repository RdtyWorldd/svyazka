# Связка

Корпоративная система взаимодействия команд: личные чаты, проекты с обсуждениями, задачи с подтверждением готовности.
Спецификация: [docs/svyazka.md](docs/svyazka.md). Почта: [docs/mail.md](docs/mail.md).

## Веб-демо

Запустите backend на порту 8000 через Docker Compose или локально с SQLite по инструкции ниже. Затем запустите клиент из корня репозитория.

```bash
cd frontend
npm ci
npm run dev
```

Откройте адрес Vite, который напечатан в терминале. По умолчанию это `http://localhost:5173`. Vite направляет запросы `/api` на `http://127.0.0.1:8000`. Другой адрес backend можно задать переменной `SVYAZKA_API_URL` в `frontend/.env.local`.

Для первого прогона создайте через Swagger (`http://localhost:8000/docs`) менеджера и исполнителя. Войдите в веб-демо под двумя аккаунтами в отдельных браузерных сессиях. От имени менеджера нажмите «Новый проект» в разделе «Проекты» и выберите исполнителя участником. В открытом проекте создайте тему через «Новая тема». Личный диалог можно начать через «Новый чат».

Чтобы посмотреть состав проекта, нажмите на его название над списком тем. В этом же окне руководитель может добавить участника или исключить его после подтверждения.

Компоновка и границы демо описаны в [interface.md](interface.md). Личные чаты и открытая переписка обновляются автоматически через REST.

Фотографии и файлы из личных чатов и тем браузер получает через FastAPI. Сервер проверяет доступ к переписке, читает файлы из хранилища и передаёт их браузеру порциями. Для локального прогона можно запустить весь Compose или запустить backend отдельно и указать адрес работающего хранилища в `MINIO_ENDPOINT`.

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
  attachments.py общий код загрузки и скачивания вложений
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

Таблицы создаются через `create_all`. Ограничения прототипа включают отсутствие отзыва JWT-сессий, пагинации общих списков и серверного поиска. Доступ заблокированного пользователя ограничивается проверкой статуса на каждом запросе.
