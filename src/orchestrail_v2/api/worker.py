"""Run a single local activity pass or Temporal-backed polling orchestration."""

import asyncio
import os
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from temporalio import workflow, activity
from ..node.workflow import TaskRunWorkflow as TaskRunWorkflow
from temporalio.common import RetryPolicy


@workflow.defn
class ExecutionWorkflow:
    @workflow.run
    async def run(self, queue: str):
        for _ in range(500):
            batch = await workflow.execute_activity(
                "pending", start_to_close_timeout=timedelta(seconds=30)
            )
            for item in batch:
                await workflow.execute_activity(
                    "advance",
                    item,
                    start_to_close_timeout=timedelta(minutes=3),
                    retry_policy=RetryPolicy(maximum_attempts=3),
                )
            await asyncio.sleep(2)
        workflow.continue_as_new(queue)


class Activities:
    def __init__(self, factory):
        self.factory = factory

    @activity.defn
    def pending(self) -> list[dict]:
        from .engine import pending

        return pending(self.factory)

    @activity.defn
    def advance(self, item: dict) -> None:
        from .engine import advance

        advance(self.factory, item)


async def serve(factory, target):
    from ..node.registry import mode
    if mode() == "TEMPORAL":
        from ..node.service import serve as serve_node
        return await serve_node(factory, target)

    # Compatibility for explicitly configured pre-0006 polling workers. They
    # can only consume LOCAL_TICK runs, never a failed Temporal delivery.
    from temporalio.client import Client
    from temporalio.worker import Worker
    from temporalio.exceptions import WorkflowAlreadyStartedError
    from .engine import NODE

    from .drill190 import isolated

    isolated(factory)
    client = await Client.connect(
        target, namespace=os.getenv("ORCHESTRAIL_TEMPORAL_NAMESPACE", "default")
    )
    queue = os.getenv("ORCHESTRAIL_TEMPORAL_TASK_QUEUE", "orchestrail-" + NODE)
    activities = Activities(factory)
    with ThreadPoolExecutor(4) as pool:
        worker = Worker(
            client,
            task_queue=queue,
            workflows=[ExecutionWorkflow],
            activities=[activities.pending, activities.advance],
            activity_executor=pool,
        )
        try:
            await client.start_workflow(ExecutionWorkflow.run, queue, id=queue, task_queue=queue)
        except WorkflowAlreadyStartedError:
            pass
        await worker.run()


def main():
    import sys
    import time
    from .app import app
    from .engine import tick

    if not app.state.execution or (not app.state.sandbox and not os.getenv("ORCHESTRAIL_TEMPORAL")):
        raise SystemExit("Requires execution and Temporal outside sandbox")
    factory = app.state.session_factory
    if os.getenv("ORCHESTRAIL_DISPATCH_MODE") == "TEMPORAL" and not os.getenv("ORCHESTRAIL_TEMPORAL"):
        raise SystemExit("Missing Temporal target")
    if address := os.getenv("ORCHESTRAIL_TEMPORAL"):
        from .worker import serve as run_worker

        asyncio.run(run_worker(factory, address))
    else:
        while True:
            tick(factory)
            if "--once" in sys.argv:
                break
            time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("worker failed") from None
