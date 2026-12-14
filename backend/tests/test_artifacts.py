from app.services.artifacts import presigned_download_url


def test_presigned_url_returns_none_without_object_store(monkeypatch):
    monkeypatch.setattr(
        "app.services.artifacts.settings.object_store_endpoint", ""
    )
    assert presigned_download_url("artifacts/a.txt") is None
