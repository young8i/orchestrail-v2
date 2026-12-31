from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import text, select

from ..ai.redaction import SENSITIVE
from ..api.auth import get_current_actor, roles
from ..api.control import Tx, WRITE, expired
from ..api.errors import fail, responses
from ..api.schemas import ExecutionNodeSummary
from ..persistence import models as m
from . import registry as reg, wire as w
from .auth import identity

router = APIRouter(prefix="/v2", responses=WRITE)
Node = Annotated[tuple, Depends(identity)]
Actor = Annotated[dict, Depends(get_current_actor)]


class AdminExecutionNodesResponse(BaseModel):
    items: list[ExecutionNodeSummary]
    summary: w.ExecutionNodesSummaryStats


def lock(db, node):
    if db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    else:
        db.execute(text("SELECT pg_advisory_xact_lock(2,hashtext(:n))"), {"n": node})
    return db.get(m.Node, node, with_for_update=True)


def runners(body, caps):
    if not all("browser:" + x in caps for x in body.browser_runners):
        fail(422, missing_items=["browser_capabilities"])
    if body.docker_ready and "docker" not in caps:
        fail(422, missing_items=["docker_capability"])
    return sorted(set(body.browser_runners))


def update_support(db, row, body, *, register=False):
    with db.no_autoflush:
        catalog = reg.supported(db, row.id, row.org_id)
    if register:
        dynamic = {key for keys in catalog.values() for key in keys}
        if not set(body.capabilities) <= reg.CAPABILITIES | dynamic:
            fail(403, "ROLE_FORBIDDEN")
    if body.supported_projects is not None:
        if not set(body.supported_projects) <= catalog.keys():
            fail(403, "ROLE_FORBIDDEN")
        row.supported_projects = sorted(set(body.supported_projects))
    if body.os_family:
        row.os_family = body.os_family


@router.post("/internal/nodes/register")
def register(request: Request, body: w.Register, actor: Node) -> w.Registration:
    node, spec = actor
    if (
        node != body.node_id
        or (request.app.state.session_factory.kw.get("info", {}).get("scope") and
            body.deployment_mode != "LOCAL_ISOLATED")
        or body.preview_proxy_endpoint != spec.get("endpoint")
        or body.temporal_task_queue != reg.queue(node)
    ):
        fail(403, "ROLE_FORBIDDEN")
    with request.app.state.session_factory.begin() as db:
        row = lock(db, node)
        if row is None:
            row = m.Node(id=node, org_id=spec["org_id"], draining=False, active_runs=0)
            db.add(row)
        elif row.org_id is None:
            from ..domain.models import ACTIVE_RUN_STATUSES

            # A previous offline runner may have the same id. Never reclaim
            # it while it owns a live workspace or has an unverified stop.
            if db.scalar(
                select(m.TaskRunRow.id).where(
                    m.TaskRunRow.node_id == node,
                    m.TaskRunRow.status.in_(ACTIVE_RUN_STATUSES),
                )
            ):
                fail(409, "ACTIVE_RUN_CONFLICT")
            row.org_id = spec["org_id"]
        elif row.org_id != spec["org_id"]:
            fail(403, "ROLE_FORBIDDEN")
        elif body.max_concurrency < reg.used(db, row):
            fail(409, "ACTIVE_RUN_CONFLICT")
        update_support(db, row, body, register=True)
        row.heartbeat = m.utcnow()
        row.deployment_mode = body.deployment_mode
        row.temporal_task_queue = body.temporal_task_queue
        row.capabilities = sorted(set(body.capabilities))
        row.browser_runners = runners(body, row.capabilities)
        row.docker_ready = body.docker_ready
        row.max_concurrency = body.max_concurrency
        row.preview_proxy_endpoint = body.preview_proxy_endpoint
        row.status = reg.status(row)
        return dict(
            node_id=node,
            status=row.status,
            heartbeat_interval_seconds=reg.INTERVAL,
            lease_ttl_seconds=reg.TTL,
        )


@router.post("/internal/nodes/heartbeat")
def heartbeat(request: Request, body: w.NodeHeartbeat, actor: Node) -> w.HeartbeatAck:
    return beat(body.node_id, request, body, actor)


@router.post("/internal/nodes/{node_id}/heartbeat")
def beat(
    node_id: w.NodeId, request: Request, body: w.Heartbeat, actor: Node
) -> w.HeartbeatAck:
    node, spec = actor
    if node != node_id:
        fail(403, "ROLE_FORBIDDEN")
    with request.app.state.session_factory.begin() as db:
        row = lock(db, node)
        if not row or row.org_id != spec["org_id"]:
            fail(403, "ROLE_FORBIDDEN")
        if body.active_runs > row.max_concurrency:
            fail(422, missing_items=["active_runs"])
        row.heartbeat = m.utcnow()
        row.docker_ready = body.docker_ready
        row.browser_runners = runners(body, row.capabilities)
        update_support(db, row, body)
        row.active_runs = body.active_runs
        row.status = reg.status(row)
        stopped = []
        for key in sorted(set(body.active_lease_ids)):
            lease = db.get(m.TestServiceLeaseRow, key)
            if (
                lease
                and lease.node_id == node
                and (
                    expired(lease.expires_at)
                    or lease.status not in ("READY", "HANDOFF")
                )
            ):
                stopped.append(key)
        row.active_lease_ids = sorted(set(body.active_lease_ids) - set(stopped))
        return dict(node_id=node, desired_status=row.status, expired_lease_ids=stopped)


@router.get("/admin/execution-nodes")
def nodes(request: Request, actor: Actor) -> AdminExecutionNodesResponse:
    with request.app.state.session_factory() as db:
        if not {"OPS", "PLATFORM_ADMIN", "AUDITOR", "PROJECT_MANAGER"}.intersection(
            roles(db, actor)
        ):
            fail(403, "ROLE_FORBIDDEN")
        rows = reg.items(db, actor["org_id"])
        return dict(items=rows, summary=reg.summary(rows))


@router.post("/admin/execution-nodes/{node_id}/drain", responses=responses(503))
def drain(
    node_id: w.NodeId, body: w.DrainExecutionNodeRequest, tx: Tx
) -> w.DrainExecutionNodeResponse:
    if SENSITIVE.search(body.reason):
        fail(422, missing_items=["sensitive_input"])

    def apply():
        row = tx.db.get(m.Node, node_id, with_for_update=True)
        if not row or row.org_id != tx.org:
            fail(404)
        if reg.status(row) == "OFFLINE":
            fail(503, "EXECUTION_NODE_OFFLINE", **reg.offline(node_id, row))
        row.draining = body.action == "DRAIN"
        row.status = reg.status(row)
        return dict(
            node_id=node_id,
            status=row.status,
            active_runs=reg.used(tx.db, row),
            operation_id=tx.key,
        )

    return tx.run("node-drain", body, apply)
