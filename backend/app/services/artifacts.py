from datetime import timedelta

from app.config import settings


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
