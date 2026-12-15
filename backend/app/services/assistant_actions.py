from typing import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AssistantAction
from app.repositories import assistant as assistant_repo
from app.services import notifier, projections

Sender = Callable[[str], Awaitable[str]]


class ActionError(Exception):
    pass


class ApprovalRequired(Exception):
    pass


async def send_draft(
    db: Session,
    tenant_id: str,
    action_id: str,
    approved: bool = False,
    send: Sender | None = None,
) -> dict:
    send = send or notifier.send_text
    action = db.scalar(
        select(AssistantAction).where(
            AssistantAction.tenant_id == tenant_id, AssistantAction.id == action_id
        )
    )
    if action is None or action.action_type != "draft":
        raise ActionError("draft action not found")

    prefs = assistant_repo.get_preferences(db, tenant_id)
    auto_send = bool(
        prefs
        and prefs.autonomy_level == "L3"
        and "auto_send" in (prefs.channels_json or [])
    )
    if not (approved or auto_send):
        raise ApprovalRequired("approval required to send draft")

    text = (action.result_json or {}).get("draft", "")
    step_id = f"message:{action.id}"
    if action.execution_id:
        projections.start_step(
            db,
            tenant_id,
            action.execution_id,
            step_id,
            "message",
            {"action_id": action.id, "channel": "assistant"},
        )
    try:
        outcome = await send(text)
    except Exception as exc:  # noqa: BLE001
        if action.execution_id:
            projections.finish_step(
                db,
                tenant_id,
                action.execution_id,
                step_id,
                "FAILED",
                error={"message": str(exc)},
            )
        raise
    if action.execution_id:
        projections.finish_step(
            db,
            tenant_id,
            action.execution_id,
            step_id,
            "SUCCEEDED" if outcome == "sent" else "FAILED",
            output_summary={"delivery": outcome},
        )
    action.status = (
        "executed" if outcome == "sent" else "skipped" if outcome == "skipped" else "failed"
    )
    action.result_json = {**(action.result_json or {}), "delivery": outcome}
    db.commit()
    return {"status": action.status, "delivery": outcome}
