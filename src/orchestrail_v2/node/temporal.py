"""Control-plane relay and node activities. PG holds decisions and effect fences."""

import asyncio
import os
from datetime import timedelta
from threading import Event

from fastapi import HTTPException
from sqlalchemy import select, update
from temporalio import activity
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy

from ..api import engine, outbox
from ..persistence import models as m
from . import registry
from .state import COMMANDS
from .workflow import TaskRunWorkflow


class TemporalOutboxReceiver:
    temporal = True

    def __init__(self, client, loop):
        self.client, self.loop = client, loop

    async def deliver(self, key, payload, kind):
        if self.client.namespace != payload["namespace"]:
            raise ValueError("wrong namespace")
        run = payload["run_id"]
        # Atomic SignalWithStart on the same workflow id, including after ACK loss.
        handle = await self.client.start_workflow(
            TaskRunWorkflow.run,
            run,
            id="run-" + run,
            task_queue=registry.queue(payload["node_id"]),
            start_signal="command",
            start_signal_args=[key],
            id_reuse_policy=(
                WorkflowIDReusePolicy.ALLOW_DUPLICATE
                if kind == "NODE_REOPEN"
                else WorkflowIDReusePolicy.REJECT_DUPLICATE
            ),
            rpc_timeout=timedelta(seconds=5),
        )
        return dict(
            command_key=key, workflow_exec_id=handle.result_run_id, real_remote_writes=0
        )

    def accept(self, command_key, kind, payload):
        if kind not in COMMANDS:
            raise ValueError()
        future = asyncio.run_coroutine_threadsafe(
            self.deliver(command_key, payload, kind), self.loop
        )
        try:
            return future.result(7)
        finally:
            future.cancel()


def relay_once(factory, receiver):
    from ..infra.gitlab import ProjectGitLab, routing_snapshot

    with factory() as db:
        pilot = db.info.get("pilot")
        if isinstance(pilot, ProjectGitLab):
            pilot.refresh(db.info.get("scope"))
    with routing_snapshot(pilot):
        return _dispatch_once(factory, receiver)


def _dispatch_once(factory, receiver):
    from ..api.lifecycle import maintenance
    from ..api.evidence import purge_replaced

    with factory.begin() as db:
        scope = db.info.get("scope")
        if scope:
            if not scope.running() or scope.role != "relay":
                return
        registry.reconcile(db)
        if not scope:
            maintenance(db)
            purge_replaced(db)
        lease = m.TestServiceLeaseRow
        expiry = update(lease)
        expiry = expiry.where(lease.status == "READY", lease.expires_at <= m.utcnow())
        if scope:
            expiry = expiry.where(lease.node_id == scope.node, lease.run_id.in_(
                select(m.TaskRunRow.id).filter_by(temporal_namespace=scope.namespace,
                                                dispatch_mode="TEMPORAL")))
        db.execute(expiry.values(status="STOPPED_EXPIRED"))
        cmd = m.OutboxRow
        commands = db.scalars(
            select(cmd.id)
            .join(m.TaskRunRow, m.TaskRunRow.id == cmd.run_id)
            .where(
                cmd.command_type.in_(COMMANDS),
                cmd.dispatch_status.in_(("PENDING", "DISPATCHING")),
                m.TaskRunRow.dispatch_mode == "TEMPORAL",
                *([m.TaskRunRow.node_id == scope.node,
                   m.TaskRunRow.temporal_namespace == scope.namespace] if scope else []),
            )
        ).all()
    for key in commands:
        try:
            outbox.dispatch(factory, key, receiver)
        except HTTPException as exc:
            if exc.detail.get("code") != "TEMPORAL_DISPATCH_FAILED":
                raise


async def connect(target):
    return await Client.connect(
        target,
        namespace=os.getenv("ORCHESTRAIL_TEMPORAL_NAMESPACE", "default"),
        lazy=True,
    )


async def relay(factory, target):
    receiver = TemporalOutboxReceiver(await connect(target), asyncio.get_running_loop())
    while True:
        await asyncio.to_thread(relay_once, factory, receiver)
        await asyncio.sleep(2)


def checkpoint(factory, run_id):
    with factory() as db:
        r = db.get(m.TaskRunRow, run_id)
        if not r or r.node_id != engine.NODE or r.dispatch_mode != "TEMPORAL":
            return {"done": True}
        t = db.get(m.TaskRow, r.task_id)
        if scope := db.info.get("scope"):
            if scope.role != "node" or not scope.matches(
                t, db.get(m.ProjectRow, t.project_id), r, db.get(m.TaskRevisionRow, r.revision_id)
            ):
                return {"done": True}
        if t.active_run_id != r.id or r.status in ("COMPLETED", "CANCELLED", "FAILED"):
            return {"done": True}
        if not r.workflow_id or not registry.live(db, r) or r.status == "STOP_UNKNOWN":
            return {}
        if r.status != "CANCELLING":
            if r.last_node_error or r.last_browser_error or t.review_required:
                return {}
            cmd = m.OutboxRow
            row = db.scalar(
                select(cmd)
                .where(
                    cmd.run_id == r.id,
                    cmd.command_type.in_(COMMANDS),
                    cmd.consumed_at.is_(None),
                    cmd.dispatch_status == "ACKED",
                )
                .order_by(cmd.id)
            )
            if row:
                return dict(run_id=r.id, command=row.id)
        x = db.get(m.Execution, run_id)
        if not x or x.phase not in (
            "DEVELOP",
            "TEST",
            "FIX",
            "REVIEW",
            "RETURNING",
            "CANCELLING",
            "STOPPING_AGENT_FOR_HANDOVER",
        ):
            return {}
        return dict(run_id=r.id, expected=t.state_version)


def apply(factory, item, cancelled=None):
    if cancelled and cancelled.is_set():
        return
    # Replay carries either the original command id or the original state_version.
    # Never rediscover the next action inside a retried write activity.
    if checkpoint(factory, item["run_id"]) != item:
        return
    try:
        if "command" in item:
            outbox.dispatch(factory, item["command"], outbox.NODE_ACTIVITY)
        else:
            engine.step(factory, **item, temporal=True)
    except HTTPException as exc:
        if exc.status_code not in (403, 409, 422, 428, 429, 503):
            raise


class Activities:
    def __init__(self, factory):
        self.factory = factory

    @activity.defn(name="node_checkpoint")
    async def read(self, run_id: str) -> dict:
        if activity.info().workflow_id != "run-" + run_id:
            return {"done": True}
        try:
            return await asyncio.to_thread(checkpoint, self.factory, run_id)
        except Exception:
            raise RuntimeError("checkpoint unavailable") from None

    @activity.defn(name="node_apply")
    async def advance(self, item: dict) -> None:
        if activity.info().workflow_id != "run-" + item["run_id"]:
            return
        stopped = Event()
        work = asyncio.create_task(
            asyncio.to_thread(apply, self.factory, item, stopped)
        )
        try:
            while not work.done():
                activity.heartbeat()
                await asyncio.wait((work,), timeout=5)
            await work
        except asyncio.CancelledError:
            stopped.set()
            # Owner cancellation fences PG first. Do not let Temporal release
            # the concurrency slot while the engine is still unwinding.
            await asyncio.gather(work, return_exceptions=True)
            raise
        except Exception:
            raise RuntimeError("node activity interrupted") from None
