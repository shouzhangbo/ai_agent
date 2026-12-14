import hashlib
import hmac

from app.services.webhook_security import (
    verify_github_signature,
    verify_webhook_token,
)


def test_github_signature_roundtrip():
    raw = b'{"a":1}'
    secret = "s3cret"
    signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    assert verify_github_signature(secret, raw, signature)
    assert not verify_github_signature(secret, raw, "sha256=bad")


def test_github_signature_disabled_without_secret():
    assert verify_github_signature("", b"x", None)


def test_webhook_token():
    assert verify_webhook_token("tok", "tok")
    assert not verify_webhook_token("tok", "bad")
    assert verify_webhook_token("", None)
