"""Authenticated handoff to a co-located worker. Validation never initializes or fetches Git."""

import hmac
import time

from ..api import lab
from ..api.control import fingerprint
from ..api.errors import fail
from ..node.auth import trust
from . import git, registry

TTL = 3600


def tag(task, project, run, heads, issued):
    spec = trust(run.node_id)
    if spec["org_id"] != task.org_id or task.org_id != project.org_id:
        raise ValueError()
    digest = fingerprint(
        [
            task.org_id,
            task.project_id,
            task.id,
            task.owner_user_id,
            task.current_revision_id,
            run.id,
            run.node_id,
            run.temporal_namespace,
            project.id,
            project.policy_version,
            project.admission,
            registry.binding(project),
            heads,
            issued,
        ]
    )
    return hmac.digest(
        spec["key"].encode(), b"staged-checkout-v1/" + digest.encode(), "sha256"
    ).hex()


def seal(task, project, run, heads):
    issued = int(time.time())
    if {"execution", "continuation"}.intersection(run.workspace_snapshot):
        raise ValueError()
    if run.workspace_snapshot.get("heads", heads) != heads or not lab.matches(run.id, heads):
        raise ValueError()
    run.workspace_snapshot = dict(
        binding=registry.binding(project),
        heads=heads,
        staged=dict(
            issued=issued,
            tag=tag(task, project, run, heads, issued),
        ),
    )


def pending(task, project, run):
    """An authenticated partial checkout can be resumed only before any handoff."""
    snap = run.workspace_snapshot
    if (
        set(snap) - {"binding", "pending"}
        or run.status != "PLANNING"
        or run.dispatch_mode != "TEMPORAL"
        or task.org_id != project.org_id
        or run.workflow_id
        or run.workflow_exec_id
        or run.last_dispatched_at
        or run.approved_plan_id
        or task.active_run_id != run.id
        or task.id != run.task_id
        or task.current_revision_id != run.revision_id
        or project.id != task.project_id
        or snap["binding"] != registry.binding(project)
    ):
        raise ValueError()
    if "pending" not in snap:
        return {}
    heads, proof = snap["pending"]
    if not (
        type(snap["pending"]) is list
        and isinstance(heads, dict)
        and heads
        and heads.keys() <= registry.registry(project).keys()
        and hmac.compare_digest(proof, tag(task, project, run, heads, "pending"))
    ):
        raise ValueError()
    return heads


def remember(task, project, run, heads):
    run.workspace_snapshot = dict(
        binding=registry.binding(project),
        pending=[heads, tag(task, project, run, heads, "pending")],
    )


def _current(db, task, run):
    # The append-only audit prevents a deleted/rolled-back continuation from
    # masquerading as an initial expiry, even if both JSON documents are replayed.
    from sqlalchemy import select
    from ..persistence.models import AuditRow

    latest = db.scalar(
        select(AuditRow.operation_id)
        .filter_by(
            org_id=task.org_id,
            project_id=task.project_id,
            task_id=task.id,
            actor_id="system",
            action="checkout-continued",
        )
        .where(AuditRow.record["run_id"].as_string() == run.id)
        .order_by(AuditRow.created_at.desc())
        .limit(1)
    )
    return latest == run.workspace_snapshot.get("continuation", {}).get("operation_id")


def _message(snap, checkpoint, issued, operation):
    # The last MAC covers every earlier event, including the original DEV.
    digest = fingerprint(
        [
            snap["binding"],
            snap["heads"],
            snap["staged"],
            checkpoint,
            snap["execution"][checkpoint - 1],
            issued,
            operation,
        ]
    )
    return b"checkout-continuation-v1/" + digest.encode()


def _continued(run, proof):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    snap = run.workspace_snapshot
    issued, n = proof["issued"], proof["checkpoint"]
    if not (
        set(proof) == {"issued", "checkpoint", "signature", "operation_id"}
        and type(n) is int
        and 1 <= n <= len(snap["execution"])
        and type(issued) is int
        and snap["staged"]["issued"] + TTL <= issued <= time.time()
    ):
        raise ValueError()
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(trust(run.node_id)["renewal_public"]))
    key.verify(bytes.fromhex(proof["signature"]), _message(snap, n, issued, proof["operation_id"]))
    return issued


def _verified_age(task, project, run, commits=None, *, check_tree=True, execution=None):
    try:
        snap = run.workspace_snapshot
        rows = registry.registry(project)
        receipt, heads = snap["staged"], snap["heads"]
        issued = receipt["issued"]
        if not (
            set(snap) - {"execution", "continuation"} == {"binding", "heads", "staged"}
            and set(receipt) == {"issued", "tag"}
            and type(issued) is int
            and issued <= time.time()
            and heads.keys() == rows.keys()
            and (commits or {}).keys() <= heads.keys()
            and task.id == run.task_id
            and task.active_run_id == run.id
            and task.project_id == project.id
            and task.current_revision_id == run.revision_id
            and snap["binding"] == registry.binding(project)
            and {r.node_selector for r in rows.values()} == {run.node_id}
            and hmac.compare_digest(receipt["tag"], tag(task, project, run, heads, issued))
        ):
            raise ValueError()
        if "execution" in snap:
            from . import provenance

            provenance.history(run, commits, execution)
        elif commits or "continuation" in snap:
            raise ValueError()
        if "continuation" in snap:
            issued = _continued(run, snap["continuation"])
        expected = heads | (commits or {})
        for key, row in rows.items():
            path = git.linked(lab.root(), run.id, key, project.id)
            if lab.git(path, "rev-parse", "refs/heads/" + row.default_target_branch) != heads[key]:
                raise ValueError()
            # Manual return can have pending edits, never a different commit.
            if not check_tree and (
                lab.git(path, "rev-parse", "HEAD") != expected[key]
                or lab.git(path, "branch", "--show-current")
                or lab.git(path, "remote")
            ):
                raise ValueError()
        if check_tree and not lab.matches(run.id, expected):
            raise ValueError()
        return time.time() - issued
    except Exception:
        pass
    fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")


def verify(task, project, run, commits=None, *, check_tree=True, db=None, execution=None):
    age = _verified_age(task, project, run, commits, check_tree=check_tree, execution=execution)
    if not 0 <= age <= TTL:
        fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")
    if "continuation" in run.workspace_snapshot:
        from ..api import engine
        from ..persistence.models import TaskRevisionRow

        scope = db.info.get("scope") if db else None
        if scope and execution:
            revision = db.get(TaskRevisionRow, run.revision_id)
            if (
                _current(db, task, run)
                and scope.matches(task, project, run, revision)
                and scope.can_dispatch(db, task, project, run, revision, "DEVELOP")
                and scope.can_dispatch(db, task, project, run, revision, "REVIEW")
                and engine.writable(db, task, project, execution, commits)
            ):
                return
        fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")


def _authorize(db, task, project, run, revision, commands):
    from ..api.control import owner_access, halts

    scope = db.info["scope"]
    actor = dict(id=task.owner_user_id, org_id=task.org_id)
    if not (
        scope.role == "relay"
        and scope.matches(task, project, run, revision)
        and run.status in ("PLANNING", "WAITING_PLAN", "RUNNING", "PAUSED")
        and (run.status == "PLANNING") == ("PLAN" in commands)
        and not task.review_required
        and not halts(db, project)
        and all(
            cmd in ("PLAN", "DEVELOP", "REVIEW")
            and scope.can_dispatch(db, task, project, run, revision, cmd)
            for cmd in commands
        )
        and scope.allowed(db, actor, project, "DEVELOPER")
    ):
        raise ValueError()
    owner_access(db, actor, task)


def _remote(db, task, project, run):
    from ..delivery.builtin_gitlab import reject_proxy
    from ..infra.gitlab import for_project, GenericGitLabAdapter

    reject_proxy()
    adapter = for_project(project, db.info["pilot"])
    if not isinstance(adapter, GenericGitLabAdapter) or adapter.write_enabled:
        raise ValueError()
    heads = run.workspace_snapshot["heads"]
    for key, row in registry.registry(project).items():
        if (
            adapter.verify(key, task.owner_user_id) is not True
            or adapter.head(run.id, key, row.default_target_branch) != heads[key]
        ):
            raise ValueError()


def renew(db, task, project, run, revision, command):
    """Before development only. The checkout must still equal the frozen remote baseline."""
    try:
        _authorize(db, task, project, run, revision, [command])
        if _verified_age(task, project, run) <= TTL:
            return
        from sqlalchemy import select
        from ..ai.port import CODER
        from ..persistence.models import Usage

        if not _current(db, task, run) or db.scalar(
            select(Usage.id).filter_by(run_id=run.id, role_profile=CODER, status="SUCCEEDED")
        ):
            raise ValueError()
        _remote(db, task, project, run)
        heads = run.workspace_snapshot["heads"]
        for key in heads:
            git.clean_checkout(lab.root(), project.id, run.id, key, heads[key])
        _authorize(db, task, project, run, revision, [command])
        _verified_age(task, project, run)
        seal(task, project, run, heads)
        return
    except Exception:
        pass
    fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")


def extend(db, task, project, run, revision, execution, command, signer):
    """Control plane only, with the task, run and execution rows locked by renew_checkout."""
    from contextlib import ExitStack

    from ..api import engine
    from ..api.control import uid
    from ..persistence.models import AuditRow
    from . import provenance
    from .platform import exclusive

    try:
        commands = ("DEVELOP", "REVIEW")
        _authorize(db, task, project, run, revision, commands)
        snap = run.workspace_snapshot
        commits = execution.data["commits"]
        expected = "REVIEW" if execution.phase in ("REVIEW", "PREFLIGHT") else "DEVELOP"
        if (
            not run.approved_plan_id
            or run.status not in ("RUNNING", "PAUSED")
            or command != expected
            or not _current(db, task, run)
            or not engine.online(db, run)
            or run.last_browser_error
            or run.last_node_error
            and run.last_node_error.get("reason") != "INVALID_HANDOFF"
        ):
            return False
        with ExitStack() as locks:
            for key in sorted(registry.registry(project)):
                _, lock = git.mirror_paths(lab.root(), project.id, key)
                locks.enter_context(exclusive(lock))

            def expired_clean():
                if _verified_age(task, project, run, commits, execution=execution) <= TTL:
                    raise ValueError()
                for key, head in (snap["heads"] | commits).items():
                    git.clean_checkout(lab.root(), project.id, run.id, key, head)

            expired_clean()
            _remote(db, task, project, run)
            provenance.evidence(db, task, project, run, execution)
            expired_clean()
            _authorize(db, task, project, run, revision, commands)
            if not engine.writable(db, task, project, execution, commits) or not engine.online(
                db, run
            ):
                return False
            issued, n, operation = int(time.time()), len(snap["execution"]), uid()
            proof = dict(
                issued=issued,
                checkpoint=n,
                operation_id=operation,
                signature=signer.sign(_message(snap, n, issued, operation)).hex(),
            )
            _continued(run, proof)
            db.add(
                AuditRow(
                    org_id=task.org_id,
                    project_id=task.project_id,
                    task_id=task.id,
                    actor_id="system",
                    operation_id=operation,
                    action="checkout-continued",
                    record=dict(run_id=run.id, checkpoint=n, issued=issued),
                )
            )
            run.workspace_snapshot = dict(snap, continuation=proof)
            return True
    except Exception:
        return False
