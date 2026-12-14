import json
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.repositories import assistant
from app.services import feishu, webhook_security
from app.services.execution_input import apply_input
from app.temporal import get_client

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


@router.post("/executions/{execution_id}")
async def execution_input_webhook(
    execution_id: str,
    body: dict,
    x_webhook_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    if not webhook_security.verify_webhook_token(
        settings.webhook_token, x_webhook_token
    ):
        raise HTTPException(status_code=401, detail="invalid webhook token")
    message_id = body.get("message_id")
    if not message_id:
        raise HTTPException(status_code=400, detail="missing message_id")

    try:
        execution, created = apply_input(
            db,
            settings.webhook_tenant_id,
            execution_id,
            str(message_id),
            approval_id=body.get("approval_id"),
            decision=body.get("decision"),
            response=body.get("response"),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=409, detail=str(exc))

    signaled = False
    if created:
        try:
            client = await get_client()
            await client.get_workflow_handle(execution.workflow_id).signal(
                "user_input", body
            )
            signaled = True
        except Exception:  # noqa: BLE001
            signaled = False
    return {"status": "accepted", "deduped": not created, "signaled": signaled}


@router.post("/github")
async def github_webhook(
    request: Request,
    x_github_event: str | None = Header(default=None),
    x_github_delivery: str | None = Header(default=None),
    x_hub_signature_256: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    raw = await request.body()
    if not webhook_security.verify_github_signature(
        settings.github_webhook_secret, raw, x_hub_signature_256
    ):
        raise HTTPException(status_code=401, detail="invalid github signature")
    if not x_github_delivery:
        raise HTTPException(status_code=400, detail="missing X-GitHub-Delivery")
    body = json.loads(raw or b"{}")
    return _ingest(
        db, "github", x_github_delivery, x_github_event or "unknown", body
    )


@router.post("/email")
def email_webhook(
    body: dict,
    x_webhook_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    if not webhook_security.verify_webhook_token(
        settings.webhook_token, x_webhook_token
    ):
        raise HTTPException(status_code=401, detail="invalid webhook token")
    external_id = body.get("message_id") or body.get("id")
    if not external_id:
        raise HTTPException(status_code=400, detail="missing message_id")
    return _ingest(db, "email", str(external_id), "email", body)


@router.post("/calendar")
def calendar_webhook(
    body: dict,
    x_webhook_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    if not webhook_security.verify_webhook_token(
        settings.webhook_token, x_webhook_token
    ):
        raise HTTPException(status_code=401, detail="invalid webhook token")
    external_id = body.get("event_id") or body.get("id")
    if not external_id:
        raise HTTPException(status_code=400, detail="missing event_id")
    return _ingest(db, "calendar", str(external_id), "calendar", body)
