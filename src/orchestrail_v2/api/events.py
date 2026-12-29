"""Notifications only wake readers. Timeline rows are the durable replay log."""

import asyncio
import json
import logging
from contextlib import asynccontextmanager, suppress
from threading import Lock

import psycopg
from fastapi import HTTPException
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from orchestrail_v2.persistence.models import DecisionRow, TaskTimelineEventRow, utcnow

from .auth import assert_task_read_access, authenticate, roles
from .schemas import SSE_DATA


class Subscription:
    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.ready = asyncio.Event()
        self.revoked = False

    def wake(self, revoke):
        self.revoked |= revoke
        self.ready.set()


class InvalidationBroker:
    def __init__(self, engine):
        self.subscribers = {}
        self.lock = Lock()
        self.pg = engine.dialect.name == "postgresql"
        self.engine = engine

    def publish(self, task=None, user=None, revoke=False):
        with self.lock:
            for sub, (uid, tid) in self.subscribers.items():
                if (user is None or uid == user) and (task is None or task == tid):
                    sub.loop.call_soon_threadsafe(sub.wake, bool(revoke))

    async def listen(self):
        args, kw = self.engine.dialect.create_connect_args(self.engine.url)
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    *args, **kw, autocommit=True
                ) as conn:
                    await conn.execute("LISTEN orchestrail_changes")
                    self.publish()
                    async for note in conn.notifies():
                        try:
                            self.publish(**json.loads(note.payload))
                        except (ValueError, TypeError):
                            continue
            except psycopg.Error:
                logging.exception("LISTEN disconnected")
                await asyncio.sleep(1)

    @asynccontextmanager
    async def lifespan(self, app):
        listener = asyncio.create_task(self.listen()) if self.pg else None
        try:
            yield
        finally:
            if listener:
                listener.cancel()
                with suppress(asyncio.CancelledError):
                    await listener
            self.engine.dispose()

    async def stream(self, factory, task_id, uid, token, dev_user, cursor, follow, sandbox):
        sub = Subscription()
        with self.lock:
            self.subscribers[sub] = (uid, task_id)

        def snapshot():
            with factory() as db:
                actor = authenticate(db, token, dev_user, sandbox=sandbox)
                task, owner = assert_task_read_access(db, actor, task_id)
                if owner and "DEVELOPER" not in roles(db, actor, task.project_id):
                    raise HTTPException(403)
                rows = db.scalars(
                    select(TaskTimelineEventRow)
                    .where(
                        TaskTimelineEventRow.task_id == task_id,
                        TaskTimelineEventRow.task_sequence > cursor,
                    )
                    .order_by(TaskTimelineEventRow.task_sequence)
                    .limit(100)
                ).all()
                todos = (
                    {
                        d.id: (task.state_version, d.todo_version, d.status)
                        for d in db.scalars(
                            select(DecisionRow).where(
                                DecisionRow.task_id == task_id,
                                DecisionRow.org_id == actor["org_id"],
                                DecisionRow.owner_user_id == uid,
                            )
                        )
                    }
                    if owner
                    else {}
                )
                from ..node.state import notification

                return rows, todos, owner, notification(db, task)

        previous = last_node = None
        try:
            while True:
                sub.ready.clear()
                try:
                    rows, todos, owner, node = await run_in_threadpool(snapshot)
                except HTTPException:
                    sub.revoked = True
                if sub.revoked:
                    yield invalidation(task_id)
                    return
                # Establish the todo baseline before announcing readiness. Notifications
                # received during this snapshot stay latched for the next pass.
                initial = previous is None
                if initial and follow:
                    yield ": connected\n\n"
                for row in rows:
                    if sub.revoked:
                        yield invalidation(task_id)
                        return
                    cursor = row.task_sequence
                    if (
                        row.notice
                        and row.notice["event"]
                        in ("delivery_repo_updated", "acceptance_lease_updated")
                        and todos
                    ):
                        prefix = (
                            "del" if row.notice["event"] == "delivery_repo_updated" else "lease"
                        )
                        yield frame(
                            f"{prefix}-{row.id}",
                            row.notice["event"],
                            task_id=task_id,
                            **row.notice["data"],
                        )
                        # Advance the numeric cursor only after delivery of the notification.
                        if sub.revoked:
                            yield invalidation(task_id)
                            return
                    if owner and row.notice and row.notice["event"] == "ai_execution_updated":
                        yield frame(
                            f"ai-{row.id}",
                            "ai_execution_updated",
                            task_id=task_id,
                            **row.notice["data"],
                        )
                        if sub.revoked:
                            yield invalidation(task_id)
                            return
                    # Never copy arbitrary event titles or tags into the stream.
                    tag = row.tag if row.tag in {"失败", "复测", "审查", "已交付"} else "更新"
                    yield frame(
                        cursor,
                        "timeline_event",
                        task_id=task_id,
                        run_id=row.run_id,
                        task_sequence=cursor,
                        tag=tag,
                        title="任务时间线已更新",
                    )
                if node and node != last_node and len(rows) < 100:
                    # Revalidate at the boundary after yielding backlog, including replay.
                    try:
                        _, _, _, node = await run_in_threadpool(snapshot)
                    except HTTPException:
                        sub.revoked = True
                    if sub.revoked:
                        yield invalidation(task_id)
                        return
                    if node and node != last_node:
                        from .control import fingerprint

                        public = {k: v for k, v in node.items() if k != "_version"}
                        yield frame("node-" + fingerprint(node)[:24], "execution_node_updated",
                                    task_id=task_id, **public)
                        last_node = node
                if previous is not None:
                    for decision, version in todos.items():
                        if sub.revoked:
                            yield invalidation(task_id)
                            return
                        old = previous.get(decision)
                        # A terminal todo changes once. Later task updates must not
                        # announce that historical decision as a fresh action.
                        if old and old[2] != "OPEN" and version[2] != "OPEN":
                            continue
                        if old != version:
                            yield frame(
                                f"todo-{version[0]}",
                                "todo_updated",
                                task_id=task_id,
                                decision_id=decision,
                                state_version=version[0],
                                todo_version=version[1],
                                action="REFRESH_REQUIRED",
                            )
                previous = todos
                if len(rows) == 100:
                    continue
                if not follow:
                    return
                if not initial and not rows:
                    yield ": heartbeat\n\n"
                try:
                    await asyncio.wait_for(sub.ready.wait(), timeout=2)
                except TimeoutError:
                    pass
        finally:
            with self.lock:
                self.subscribers.pop(sub, None)


def frame(identifier, event, **data):
    return (
        f"id: {identifier}\nevent: {event}\ndata: {SSE_DATA[event](**data).model_dump_json()}\n\n"
    )


def invalidation(task):
    now = utcnow()
    return frame(
        f"inv-{int(now.timestamp())}",
        "permission_invalidated",
        type="PERMISSION_INVALIDATED",
        task_id=task,
        reason_code="PERMISSION_REVOKED",
        occurred_at=now.isoformat().replace("+00:00", "Z"),
    )
