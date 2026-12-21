from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.admin.router import router as admin_router
from app.chats.router import router as chats_router
from app.config import settings
from app.db import Base, SessionLocal, engine
from app.errors import AppError
from app import migrations
from app.notifications import router as notifications_router
from app.mail.router import router as mail_router
from app.projects.router import router as projects_router
from app.storage import get_storage
from app.tasks.router import router as tasks_router
from app.users.router import router as users_router
from app.users.service import ensure_first_admin
import app.audit  # noqa: F401  (публикация записей журнала после commit)
import app.models  # noqa: F401  (регистрирует таблицы)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)       # новые таблицы; новые столбцы — migrations/001_admin.sql
    added = migrations.upgrade(engine)
    if added:
        print("Добавлены столбцы users:", ", ".join(added))
    with SessionLocal() as db:
        ensure_first_admin(db, settings.admin_login, settings.admin_password)
    try:
        get_storage().ensure_bucket()
    except Exception as e:                 # MinIO может быть ещё не поднят
        print("MinIO недоступен:", e)
    yield


app = FastAPI(title="Связка", version="0.1.0", lifespan=lifespan)


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


for r in (users_router, chats_router, projects_router, tasks_router, mail_router, notifications_router, admin_router):
    app.include_router(r)


@app.get("/health")
def health():
    return {"status": "ok"}
