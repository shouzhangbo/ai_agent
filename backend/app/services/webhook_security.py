import hashlib
import hmac


def verify_github_signature(
    secret: str, raw_body: bytes, signature_header: str | None
) -> bool:
    if not secret:
        return True
    if not signature_header:
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def verify_webhook_token(
    expected: str, provided: str | None
) -> bool:
    if not expected:
        return True
    return hmac.compare_digest(expected, provided or "")
