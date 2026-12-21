from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # База данных. Для локального запуска без Docker подойдёт SQLite.
    database_url: str = "sqlite:///./svyazka.db"

    # JWT для REST API
    secret_key: str = "dev-secret-change-me"
    access_token_minutes: int = 60 * 8
    bcrypt_rounds: int = 12

    # Первый администратор, создаётся при старте, если в БД нет пользователей
    admin_login: str = "admin"
    admin_password: str = "admin123"

    # MinIO (хранилище вложений)
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "svyazka"
    minio_secure: bool = False

    # Centrifugo (сообщения в реальном времени). Пустой URL = отключено.
    centrifugo_url: str = ""
    centrifugo_api_key: str = ""
    centrifugo_secret: str = "dev-centrifugo-secret"


settings = Settings()
