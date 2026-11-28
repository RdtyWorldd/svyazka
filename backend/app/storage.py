"""Хранилище вложений (MinIO). В тестах подменяется на FakeStorage."""
import io
import uuid
from datetime import timedelta

from minio import Minio

from app.config import settings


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
        self.client.put_object(self.bucket, key, io.BytesIO(data), len(data), content_type=content_type)
        return key

    def url(self, key: str) -> str:
        return self.client.presigned_get_object(self.bucket, key, expires=timedelta(hours=1))


class FakeStorage:
    def __init__(self):
        self.files: dict[str, bytes] = {}

    def ensure_bucket(self):
        pass

    def put(self, folder, file_name, data, content_type) -> str:
        key = f"{folder}/{uuid.uuid4().hex}-{file_name}"
        self.files[key] = data
        return key

    def url(self, key: str) -> str:
        return f"http://fake-storage/{key}"


_storage = None


def get_storage():
    global _storage
    if _storage is None:
        _storage = MinioStorage()
    return _storage
