from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
# SQLite в памяти (тесты): одно общее соединение, иначе у каждого соединения своя пустая БД
extra = {"poolclass": StaticPool} if settings.database_url in ("sqlite://", "sqlite:///:memory:") else {}
engine = create_engine(settings.database_url, connect_args=connect_args, **extra)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
