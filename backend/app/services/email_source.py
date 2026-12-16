import email
import email.header
import imaplib
import re
from typing import Any

from app.models import CapabilityConnection
from app.services.secrets import resolve_secret_ref

_DEFAULT_HOSTS = {
    "gmail": "imap.gmail.com",
    "outlook": "outlook.office365.com",
}
_MAX_BODY_CHARS = 8000


def _decode_header(value: Any) -> str:
    if value is None:
        return ""
    try:
        return str(email.header.make_header(email.header.decode_header(value)))
    except Exception:  # noqa: BLE001
        return str(value)


def _extract_body(message: email.message.Message) -> str:
    plain = None
    html = None
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_maintype() != "text":
                continue
            payload = part.get_payload(decode=True) or b""
            charset = part.get_content_charset() or "utf-8"
            text = payload.decode(charset, errors="replace")
            if part.get_content_subtype() == "plain" and plain is None:
                plain = text
            elif part.get_content_subtype() == "html" and html is None:
                html = text
    else:
        payload = message.get_payload(decode=True) or b""
        charset = message.get_content_charset() or "utf-8"
        text = payload.decode(charset, errors="replace")
        if message.get_content_subtype() == "html":
            html = text
        else:
            plain = text
    body = plain or (re.sub(r"<[^>]+>", " ", html) if html else "")
    return body.strip()[:_MAX_BODY_CHARS]


def parse_email_message(raw: bytes, uid: str | int | None = None) -> dict[str, Any]:
    message = email.message_from_bytes(raw)
    message_id = (message.get("Message-ID") or "").strip()
    external_id = message_id or (f"uid:{uid}" if uid is not None else "")
    return {
        "external_id": external_id,
        "event_type": "email",
        "payload": {
            "message_id": message_id or None,
            "subject": _decode_header(message.get("Subject")),
            "from": _decode_header(message.get("From")),
            "to": _decode_header(message.get("To")),
            "date": message.get("Date"),
            "text": _extract_body(message),
            "uid": uid,
            "source": "email",
        },
    }


def _uid_list(data: list[Any]) -> list[int]:
    if not data or data[0] is None:
        return []
    raw = data[0]
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="ignore")
    return sorted({int(token) for token in str(raw).split() if token.isdigit()})


def fetch_imap(
    connection: CapabilityConnection, limit: int = 30
) -> tuple[list[dict[str, Any]], str | None]:
    cfg = connection.config_json or {}
    host = cfg.get("host") or _DEFAULT_HOSTS.get(connection.provider)
    if not host:
        raise ValueError("email host is required")
    port = int(cfg.get("port") or 993)
    use_ssl = cfg.get("ssl", True)
    username = cfg.get("username") or cfg.get("email")
    if not username:
        raise ValueError("email username is required")
    mailbox = cfg.get("mailbox") or "INBOX"
    secret = resolve_secret_ref(connection.secret_ref)
    try:
        start_uid = int(connection.cursor) + 1 if (connection.cursor or "").isdigit() else 1
    except ValueError:
        start_uid = 1

    client = (
        imaplib.IMAP4_SSL(host, port)
        if use_ssl
        else imaplib.IMAP4(host, port)
    )
    items: list[dict[str, Any]] = []
    max_uid: int | None = None
    try:
        if connection.auth_type == "oauth":
            auth_string = f"user={username}\x01auth=Bearer {secret}\x01\x01"
            client.authenticate(
                "XOAUTH2", lambda _: auth_string.encode("utf-8")
            )
        else:
            client.login(username, secret)
        client.select(mailbox)
        typ, data = client.uid("search", None, f"UID {start_uid}:*")
        if typ != "OK":
            raise RuntimeError("imap search failed")
        uids = [uid for uid in _uid_list(data) if uid >= start_uid][:limit]
        for uid in uids:
            typ, msg_data = client.uid("fetch", str(uid), "(BODY.PEEK[])")
            if typ != "OK" or not msg_data:
                continue
            raw = None
            for part in msg_data:
                if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], bytes):
                    raw = part[1]
                    break
            if raw is None:
                continue
            item = parse_email_message(raw, uid=uid)
            items.append(item)
            max_uid = uid if max_uid is None else max(max_uid, uid)
    finally:
        try:
            client.logout()
        except Exception:  # noqa: BLE001
            pass
    new_cursor = str(max_uid) if max_uid is not None else connection.cursor
    return items, new_cursor
