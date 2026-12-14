from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.repositories import assistant
from app.services import feishu

router = APIRouter(prefix="/v1/webhooks")


@router.post("/feishu")
def feishu_webhook(
    body: dict[str, Any],
    db: Session = Depends(get_db),
) -> dict:
    parsed = feishu.parse_feishu_event(body)

    if parsed["kind"] == "challenge":
        return {"challenge": parsed["challenge"]}

    if (
        settings.feishu_verification_token
        and parsed.get("token") != settings.feishu_verification_token
    ):
        raise HTTPException(status_code=401, detail="invalid feishu token")

    event_id = parsed.get("event_id")
    if not event_id:
        raise HTTPException(status_code=400, detail="missing event_id")

    row, created = assistant.ingest_event(
        db,
        settings.feishu_tenant_id,
        "feishu",
        str(event_id),
        parsed.get("event_type") or "unknown",
        parsed.get("event") or {},
    )
    if (
        settings.feishu_auto_process
        and created
        and assistant.should_auto_process(
            parsed.get("event") or {}, parsed.get("event_type")
        )
    ):
        assistant.process_inbox(db, settings.feishu_tenant_id, row.id, "feishu")
    return {"code": 0}


def _ingest(
    db: Session,
    source: str,
    external_id: str,
    event_type: str,
    payload: dict,
) -> dict:
    row, created = assistant.ingest_event(
        db, settings.feishu_tenant_id, source, external_id, event_type, payload
    )
    if (
        settings.feishu_auto_process
        and created
        and assistant.should_auto_process(payload, event_type)
    ):
        assistant.process_inbox(db, settings.feishu_tenant_id, row.id, source)
    return {"id": row.id, "deduped": not created}


@router.post("/github")
def github_webhook(
    body: dict,
    x_github_event: str | None = Header(default=None),
    x_github_delivery: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    if not x_github_delivery:
        raise HTTPException(status_code=400, detail="missing X-GitHub-Delivery")
    return _ingest(
        db, "github", x_github_delivery, x_github_event or "unknown", body
    )


@router.post("/email")
def email_webhook(body: dict, db: Session = Depends(get_db)) -> dict:
    external_id = body.get("message_id") or body.get("id")
    if not external_id:
        raise HTTPException(status_code=400, detail="missing message_id")
    return _ingest(db, "email", str(external_id), "email", body)


@router.post("/calendar")
def calendar_webhook(body: dict, db: Session = Depends(get_db)) -> dict:
    external_id = body.get("event_id") or body.get("id")
    if not external_id:
        raise HTTPException(status_code=400, detail="missing event_id")
    return _ingest(db, "calendar", str(external_id), "calendar", body)
