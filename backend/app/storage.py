"""Хранилище вложений (MinIO). В тестах подменяется на FakeStorage."""
import io
import uuid
from datetime import timedelta

from minio import Minio
from minio.error import S3Error
from urllib3 import HTTPResponse
from urllib3.exceptions import HTTPError

from app.config import settings
from app.errors import NotFound, ServiceUnavailable


class MinioStorage:
    def __init__(self):
        self.client = Minio(settings.minio_endpoint, settings.minio_access_key,
                            settings.minio_secret_key, secure=settings.minio_secure)
        self.bucket = settings.minio_bucket

    def ensure_bucket(self):
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    def put(self, folder: str, file_name: str, data: bytes, content_type: str) -> str:
        key = f"{folder}/{uuid.uuid4().hex}-{file_name}"
        try:
            self.client.put_object(self.bucket, key, io.BytesIO(data), len(data), content_type=content_type)
        except (S3Error, HTTPError) as exc:
            raise ServiceUnavailable("Не удалось сохранить вложение") from exc
        return key

    def remove(self, key: str):
        self.client.remove_object(self.bucket, key)

    def usage(self) -> int:
        """Суммарный объём объектов в бакете (байты)."""
        try:
            return sum(obj.size or 0 for obj in self.client.list_objects(self.bucket, recursive=True))
        except (S3Error, HTTPError) as exc:
            raise ServiceUnavailable("Хранилище вложений недоступно") from exc

    def url(self, key: str) -> str:
        return self.client.presigned_get_object(self.bucket, key, expires=timedelta(hours=1))

    def open(self, key: str) -> HTTPResponse:
        try:
            return self.client.get_object(self.bucket, key)
        except S3Error as exc:
            if exc.code in ("NoSuchKey", "NoSuchObject"):
                raise NotFound("Файл вложения не найден") from exc
            raise ServiceUnavailable("Не удалось получить вложение из хранилища") from exc
        except HTTPError as exc:
            raise ServiceUnavailable("Хранилище вложений недоступно") from exc


class FakeStorage:
    def __init__(self):
        self.files: dict[str, tuple[bytes, str]] = {}

    def ensure_bucket(self):
        pass

    def put(self, folder, file_name, data, content_type) -> str:
        key = f"{folder}/{uuid.uuid4().hex}-{file_name}"
        self.files[key] = (data, content_type)
        return key

    def remove(self, key):
        self.files.pop(key, None)

    def usage(self) -> int:
        return sum(len(data) for data, _ in self.files.values())

    def url(self, key: str) -> str:
        return f"http://fake-storage/{key}"

    def open(self, key: str) -> HTTPResponse:
        if key not in self.files:
            raise NotFound("Файл вложения не найден")
        data, content_type = self.files[key]
        return HTTPResponse(
            body=io.BytesIO(data), preload_content=False,
            headers={"Content-Type": content_type, "Content-Length": str(len(data))},
        )


_storage = None


def get_storage():
    global _storage
    if _storage is None:
        _storage = MinioStorage()
    return _storage
