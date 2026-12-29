"""Per-run deterministic orchestration. Only opaque ids enter Temporal history."""

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy


@workflow.defn
class TaskRunWorkflow:
    def __init__(self):
        self.dirty = False
        self.seen = set()

    @workflow.signal
    def command(self, key: str):
        if key not in self.seen:
            self.seen.add(key)
            self.dirty = True

    @workflow.run
    async def run(self, run_id: str):
        # A signal is only a wakeup. A committed PG receipt is mandatory even
        # when the signal raced the ACK or was delivered in a different order.
        for _ in range(500):
            self.dirty = False
            item = await workflow.execute_activity(
                "node_checkpoint", run_id, start_to_close_timeout=timedelta(seconds=30)
            )
            if item.get("done"):
                if self.dirty:  # A reopen raced the final checkpoint.
                    continue
                return
            if item:
                await workflow.execute_activity(
                    "node_apply",
                    item,
                    start_to_close_timeout=timedelta(minutes=6),
                    heartbeat_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(
                        initial_interval=timedelta(seconds=3),
                        maximum_interval=timedelta(seconds=30),
                    ),
                )
            try:
                await workflow.wait_condition(
                    lambda: self.dirty, timeout=2 if item else 5
                )
            except asyncio.TimeoutError:
                pass
        workflow.continue_as_new(run_id)
