"""Read-only checks. No poll, worker, start or signal."""

import asyncio
from datetime import timedelta
from temporalio.client import Client
from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest
from temporalio.api.enums.v1 import TaskQueueType
from temporalio.api.taskqueue.v1 import TaskQueue

from bootstrap190 import TARGET


async def inspect():
    client = await Client.connect("127.0.0.1:17233", namespace="default")
    for kind in (
        TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW,
        TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY,
    ):
        result = await client.workflow_service.describe_task_queue(
            DescribeTaskQueueRequest(
                namespace="default",
                task_queue=TaskQueue(name=TARGET),
                task_queue_type=kind,
                include_task_queue_status=True,
            ),
            timeout=timedelta(seconds=4),
        )
        count = len(result.pollers)
        backlog = result.task_queue_status.backlog_count_hint
        print(
            TARGET, TaskQueueType.Name(kind), "pollers", count, "backlog_hint", backlog
        )
        if count or backlog:
            raise ValueError()
    result = await client.count_workflows(query="WorkflowId = '" + TARGET + "'")
    print("matching workflows", result.count)
    if result.count:
        raise ValueError()


if __name__ == "__main__":
    try:
        asyncio.run(asyncio.wait_for(inspect(), 15))
    except Exception:
        raise SystemExit("queue unavailable or occupied")
