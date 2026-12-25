"""SSE 无敏感正文失效通知与按 task_sequence 续传事件总线（V2-002 / V2-013）。"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any


class InvalidationBroker:
    """向已打开的客户端推送不含敏感正文的权限失效通知，提示页面立即隐藏材料并重读。"""

    def __init__(self) -> None:
        self._subscribers: dict[tuple[str, str], list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)

    def subscribe(self, user_id: str, task_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
        self._subscribers[(user_id, task_id)].append(q)
        return q

    def unsubscribe(self, user_id: str, task_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        queues = self._subscribers.get((user_id, task_id))
        if queues and q in queues:
            queues.remove(q)

    def publish_invalidation(self, user_id: str, task_id: str, reason_code: str) -> int:
        """只发送事件类型、任务号与原因码，严禁携带敏感正文、凭据或内部地址。"""
        payload = {
            "type": "PERMISSION_INVALIDATED",
            "task_id": task_id,
            "reason_code": reason_code,
        }
        delivered = 0
        for q in list(self._subscribers.get((user_id, task_id), [])):
            try:
                q.put_nowait(payload)
                delivered += 1
            except asyncio.QueueFull:
                pass
        return delivered


def format_sse_frame(*, event_id: str, event_name: str, data: dict[str, Any]) -> str:
    return f"id: {event_id}\nevent: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
