import asyncio

from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy

from app.config import settings
from app.db import SessionLocal
from app.repositories import dispatches
from runtime.workflows.root import RootWorkflow


async def main() -> None:
    client = await Client.connect(
        settings.temporal_address, namespace=settings.temporal_namespace
    )
    with SessionLocal() as db:
        recovered = dispatches.recover_stuck_submitting(db)
        if recovered:
            print(f"recovered {recovered} stuck dispatches")
    while True:
        with SessionLocal() as db:
            dispatch = dispatches.claim_one(db)
        if dispatch is None:
            await asyncio.sleep(settings.dispatcher_poll_seconds)
            continue
        try:
            await client.start_workflow(
                RootWorkflow.run,
                dispatch.payload_json,
                id=dispatch.workflow_id,
                task_queue=settings.temporal_task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
            )
            with SessionLocal() as db:
                dispatches.mark_submitted(db, dispatch.id)
        except Exception as exc:  # noqa: BLE001
            with SessionLocal() as db:
                dispatches.mark_failed(db, dispatch.id, str(exc))
            await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
