import ipaddress
from urllib.parse import urlparse

BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata"}


def _is_blocked_host(host: str) -> bool:
    if not host:
        return True
    if host.lower() in BLOCKED_HOSTS:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
    )


def check_outbound_url(
    raw: str, allow_loopback_http: bool = False
) -> tuple[bool, str]:
    if not raw or len(raw) > 2000:
        return False, "empty or too long"
    if any(ch.isspace() for ch in raw):
        return False, "whitespace not allowed"
    parsed = urlparse(raw)
    if parsed.username or parsed.password:
        return False, "credentials in url are not allowed"
    if parsed.scheme not in {"https", "http"}:
        return False, "only https is allowed"
    if not parsed.hostname:
        return False, "missing host"

    loopback = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme == "http":
        if not (allow_loopback_http and loopback):
            return False, "http is not allowed"
    elif _is_blocked_host(parsed.hostname):
        return False, "private or metadata host is blocked"
    return True, "ok"
