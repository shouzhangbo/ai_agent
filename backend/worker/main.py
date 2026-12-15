import asyncio

from temporalio.client import Client
from temporalio.worker import Worker

from app.config import settings
from runtime.activities import core, device
from runtime.workflows.root import RootWorkflow
from runtime.workflows.task import TaskWorkflow


async def main() -> None:
    client = await Client.connect(
        settings.temporal_address, namespace=settings.temporal_namespace
    )
    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[RootWorkflow, TaskWorkflow],
        activities=[
            core.set_status,
            core.append_event,
            core.understand,
            core.plan,
            core.build_agent_context,
            core.persist_plan,
            core.set_task_status,
            core.llm_call,
            core.mcp_call,
            core.create_approval,
            core.consume_approval,
            core.check_tool_policy,
            core.evaluate,
            device.local_tool_call,
            core.aggregate,
        ],
    )
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
