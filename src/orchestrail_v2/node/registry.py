"""A locked node row serializes admissions. Heartbeats can never release a PG fence."""

import os
from datetime import timedelta

from sqlalchemy import func, select

from ..workspace import registry as projects
from ..api.control import as_utc, expired
from ..api.errors import fail
from ..domain.models import ACTIVE_RUN_STATUSES
from ..persistence import models as m

TTL = 90
INTERVAL = 15
PLAY = "playwright_chromium"
EGO = "ego_lite"
STUB = "deterministic_stub"
RUNNERS = (PLAY, EGO, STUB)
CAPABILITIES = {
    "docker",
    "snapshot",
    "browser",
    "cli_agent:engineer",
    *("browser:" + runner for runner in RUNNERS),
}


def mode():
    value = os.getenv("ORCHESTRAIL_DISPATCH_MODE", "LOCAL_TICK")
    if value not in ("LOCAL_TICK", "TEMPORAL"):
        raise ValueError("Invalid dispatch mode")
    return value


def queue(node):
    return "orchestrail-node-" + node


def status(row):
    if not row or expired(row.heartbeat + timedelta(seconds=TTL)):
        return "OFFLINE"
    return "DRAINING" if row.draining else "ONLINE"


def active(db, row):
    run, task = m.TaskRunRow, m.TaskRow
    return db.scalar(
        select(func.count())
        .select_from(run)
        .join(task, task.active_run_id == run.id)
        .where(
            run.node_id == row.id,
            run.status.in_(ACTIVE_RUN_STATUSES),
            run.dispatch_mode == "TEMPORAL",
            task.org_id == row.org_id,
        )
    )


def used(db, row):
    return max(row.active_runs, active(db, row))


def items(db, org=None):
    stmt = select(m.Node).where(m.Node.org_id.is_not(None)).order_by(m.Node.id)
    if org:
        stmt = stmt.filter_by(org_id=org)
    return [
        dict(
            node_id=n.id,
            os_family=n.os_family,
            supported_projects=n.supported_projects,
            status=status(n),
            deployment_mode=n.deployment_mode,
            temporal_task_queue=n.temporal_task_queue,
            capabilities=n.capabilities,
            browser_runners=n.browser_runners,
            max_concurrency=n.max_concurrency,
            active_runs=used(db, n),
            docker_ready=n.docker_ready,
            last_heartbeat_at=as_utc(n.heartbeat),
        )
        for n in db.scalars(stmt)
    ]


def summary(rows):
    return dict(
        **{
            s.lower(): sum(n["status"] == s for n in rows)
            for s in ("ONLINE", "DRAINING", "OFFLINE")
        },
        total_slots=sum(n["max_concurrency"] for n in rows),
        used_slots=sum(n["active_runs"] for n in rows),
    )


def project_node(p):
    nodes = {a.node_selector for a in projects.registry(p).values()
             if a.modifiable or a.workspace_kind == projects.REAL}
    return next(iter(nodes)) if len(nodes) == 1 else None


def supported(db, node, org=None):
    query = select(m.ProjectRow).order_by(m.ProjectRow.id)
    if org:
        query = query.filter_by(org_id=org)
    return {
        p.id: sorted(projects.registry(p)) for p in db.scalars(query)
        if p.readiness_status == "READY" and project_node(p) == node
    }


def defaults(p, sandbox):
    config = p.admission or {}
    default = config.get("default_browser_runner", PLAY)
    if default not in RUNNERS or (default == STUB and not sandbox):
        default = PLAY
    allowed = config.get("allowed_browser_runners", [PLAY])
    return default, [
        k
        for k in RUNNERS
        if isinstance(allowed, list) and k in allowed and (sandbox or k != STUB)
    ]


def selected(w, revision, body=None):
    p, t = w.project, w.task
    default, allowed = defaults(p, w.request.app.state.sandbox)
    runner = getattr(body, "browser_runner", None) or revision.browser_runner or default
    policy = getattr(body, "browser_profile_policy", None)
    row = w.db.get(m.Node, project_node(p)) if project_node(p) else None
    managed = row and row.org_id == p.org_id
    visual = projects.preview_mode(p) == projects.MANAGED
    if (
        (runner not in allowed and (visual or getattr(body, "browser_runner", None)))
        or (
            runner == STUB
            and (mode() != "LOCAL_TICK" or revision.delivery_mode == "REAL")
        )
        or (policy and (runner != EGO or policy != "ISOLATED_EPHEMERAL"))
        or (visual and managed and status(row) == "ONLINE" and runner not in row.browser_runners)
        or (visual and runner == EGO and mode() == "TEMPORAL" and not managed)
    ):
        fail(
            422,
            "BROWSER_RUNNER_NOT_ALLOWED",
            requested_runner=runner,
            allowed_runners=allowed,
            missing_items=["browser_runner_or_profile"],
        )
    t.browser_runner = revision.browser_runner = runner
    t.browser_profile_policy = revision.browser_profile_policy = (
        "ISOLATED_EPHEMERAL" if runner == EGO else None
    )


def offline(node_id, row, run_id=None):
    return dict(
        node_id=node_id,
        run_id=run_id,
        safe_stop_available=True,
        last_heartbeat_at=as_utc(row.heartbeat).isoformat() if row else None,
    )


def reserve(w, revision):
    selected(w, revision)
    db, p = w.db, w.project
    node_id = project_node(p)
    row = (
        db.get(m.Node, node_id, with_for_update=True, populate_existing=True)
        if node_id
        else None
    )
    temporal = mode() == "TEMPORAL"
    if row and row.org_id and row.org_id != p.org_id:
        row = None
    if temporal or (row and row.org_id):
        if not row or not row.org_id or status(row) == "OFFLINE":
            fail(503, "EXECUTION_NODE_OFFLINE", **offline(node_id, row))
        if status(row) == "DRAINING":
            fail(
                409,
                "EXECUTION_NODE_DRAINING",
                node_id=node_id,
                active_runs=used(db, row),
                reason="DRAINING",
            )
        visual = projects.preview_mode(p) == projects.MANAGED
        if visual and revision.browser_runner not in row.browser_runners:
            fail(
                422,
                "BROWSER_RUNNER_NOT_ALLOWED",
                requested_runner=revision.browser_runner,
                allowed_runners=row.browser_runners,
                missing_items=["node_browser"],
            )
        if used(db, row) >= row.max_concurrency:
            fail(
                409,
                "ACTIVE_RUN_CONFLICT",
                missing_items=["node_slot"],
                counts_against_fix_limit=False,
            )
        required = set()
        if row.supported_projects is None:
            required = {a.repo_key for a in projects.registry(p).values() if a.modifiable}
        elif p.id not in row.supported_projects:
            fail(422, missing_items=["supported_projects"])
        from ..ai.port import mode as ai_mode

        if ai_mode() == "cli_agent":
            required.add("cli_agent:engineer")
        if (
            not (required | {"snapshot"}) <= set(row.capabilities)
            or (visual and not projects.real(p) and (not row.docker_ready or "docker" not in row.capabilities))
        ):
            fail(422, missing_items=["node_capabilities"])
        if not temporal:
            # No Outbox command exists yet. An admission conflict cannot be
            # described as a failed Temporal delivery awaiting reconciliation.
            fail(422, missing_items=["dispatch_mode"])
    if temporal:
        w.task.execution_node_id = revision.execution_node_id = node_id
        return dict(
            node_id=node_id,
            dispatch_mode="TEMPORAL",
            temporal_namespace=os.getenv("ORCHESTRAIL_TEMPORAL_NAMESPACE", "default"),
        )
    w.task.execution_node_id = revision.execution_node_id = None
    return dict(node_id="CONTROL_ONLY", dispatch_mode="LOCAL_TICK")


def live(db, run):
    node = db.get(m.Node, run.node_id)
    if status(node) == "OFFLINE":
        return False
    if run.dispatch_mode == "TEMPORAL":
        t = db.get(m.TaskRow, run.task_id)
        return bool(
            node.org_id
            and node.org_id == t.org_id
            and node.temporal_task_queue == queue(run.node_id)
            and (node.supported_projects is None or t.project_id in node.supported_projects)
        )
    from ..api.engine import CAPS

    return not node.org_id and CAPS.issubset(node.capabilities)


def reconcile(db):
    """Offline nodes keep all reservations, including STOP_UNKNOWN."""
    scope = db.info.get("scope")
    for n in db.scalars(
        select(m.Node)
        .where(m.Node.org_id.is_not(None), *([m.Node.id == scope.node] if scope else []))
        .with_for_update(skip_locked=True)
    ):
        n.status = status(n)
    run = m.TaskRunRow
    for r in db.scalars(
        select(run)
        .where(run.dispatch_mode == "TEMPORAL", run.status.in_(ACTIVE_RUN_STATUSES),
               *([run.node_id == scope.node, run.temporal_namespace == scope.namespace]
                 if scope else []))
        .with_for_update(skip_locked=True)
    ):
        if not live(db, r) and not r.last_node_error:
            from .state import error

            r.last_node_error = error(
                "EXECUTION_NODE_OFFLINE",
                **offline(r.node_id, db.get(m.Node, r.node_id), r.id),
            )


def available(rows, *, require_docker=True):
    return sorted(
        {
            runner
            for n in rows
            if n["status"] == "ONLINE" and (n["docker_ready"] or not require_docker)
            for runner in n["browser_runners"]
            if runner != STUB
        }
    )


def health(db, execution):
    return dict(
        dispatch_mode=mode(),
        available_browser_runners=available(items(db)) if execution else [],
    )


def readiness(db, p, sandbox):
    default, allowed = defaults(p, sandbox)
    rows = [
        n for n in items(db, p.org_id)
        if n["node_id"] == project_node(p)
        and (n["supported_projects"] is None or p.id in n["supported_projects"])
    ]
    if rows or mode() == "TEMPORAL":
        runners = available(rows, require_docker=not projects.real(p))
        allowed = [k for k in allowed if k in runners]
    return dict(
        default_browser_runner=default,
        allowed_browser_runners=allowed,
        execution_nodes=rows,
    )
