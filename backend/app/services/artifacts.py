from datetime import timedelta
from io import BytesIO

from app.config import settings


class StorageUnavailable(RuntimeError):
    pass


def _client():
    if not settings.object_store_endpoint:
        raise StorageUnavailable("object store not configured")
    try:
        from minio import Minio
    except Exception as exc:  # noqa: BLE001
        raise StorageUnavailable("minio client unavailable") from exc
    return Minio(
        settings.object_store_endpoint,
        access_key=settings.object_store_access_key,
        secret_key=settings.object_store_secret_key,
        secure=settings.object_store_secure,
    )


def upload_bytes(
    object_key: str, data: bytes, content_type: str | None = None
) -> str:
    client = _client()
    try:
        if not client.bucket_exists(settings.object_store_bucket):
            client.make_bucket(settings.object_store_bucket)
        client.put_object(
            settings.object_store_bucket,
            object_key,
            BytesIO(data),
            len(data),
            content_type=content_type or "application/octet-stream",
        )
    except StorageUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise StorageUnavailable(f"upload failed: {exc}") from exc
    return object_key


def presigned_download_url(object_key: str, expires_seconds: int = 3600) -> str | None:
    if not settings.object_store_endpoint:
        return None
    try:
        from minio import Minio
    except Exception:  # noqa: BLE001
        return None
    try:
        client = Minio(
            settings.object_store_endpoint,
            access_key=settings.object_store_access_key,
            secret_key=settings.object_store_secret_key,
            secure=settings.object_store_secure,
        )
        return client.presigned_get_object(
            settings.object_store_bucket,
            object_key,
            expires=timedelta(seconds=expires_seconds),
        )
    except Exception:  # noqa: BLE001
        return None
