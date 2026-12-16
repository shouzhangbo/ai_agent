import asyncio
import logging

from temporalio.client import Client

from app.config import settings
from app.db import SessionLocal
from app.repositories import executions as exec_repo
from app.services import reconciler

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("reconciler")


async def reconcile_once(client: Client) -> int:
    with SessionLocal() as db:
        pending = [
            (row.tenant_id, row.id, row.workflow_id)
            for row in exec_repo.list_unsettled_executions(
                db, settings.reconciler_batch_size
            )
        ]
    changed = 0
    for tenant_id, execution_id, workflow_id in pending:
        handle = client.get_workflow_handle(workflow_id)
        workflow_state = None
        workflow_result = None
        try:
            description = await handle.describe()
            temporal_status = description.status.name
        except Exception as exc:  # noqa: BLE001
            if "not found" in str(exc).lower():
                temporal_status = "MISSING"
            else:
                logger.warning(
                    "describe failed for %s: %s", workflow_id, exc
                )
                continue
        if temporal_status == "RUNNING":
            try:
                workflow_state = await handle.query("state")
            except Exception:  # noqa: BLE001
                workflow_state = None
        elif temporal_status == "COMPLETED":
            try:
                workflow_result = await handle.result()
            except Exception:  # noqa: BLE001
                workflow_result = None
        with SessionLocal() as db:
            before = exec_repo.get_execution(db, tenant_id, execution_id).status
            after = reconciler.reconcile_execution(
                db,
                tenant_id,
                execution_id,
                temporal_status,
                workflow_state=workflow_state,
                workflow_result=workflow_result,
            )
        if before != after:
            changed += 1
            logger.info(
                "reconciled %s: %s -> %s (temporal=%s)",
                execution_id,
                before,
                after,
                temporal_status,
            )
    return changed


async def main() -> None:
    client = await Client.connect(
        settings.temporal_address, namespace=settings.temporal_namespace
    )
    logger.info("reconciler started")
    while True:
        try:
            await reconcile_once(client)
        except Exception as exc:  # noqa: BLE001
            logger.warning("reconcile cycle failed: %s", exc)
        await asyncio.sleep(settings.reconciler_interval_seconds)


if __name__ == "__main__":
    asyncio.run(main())
