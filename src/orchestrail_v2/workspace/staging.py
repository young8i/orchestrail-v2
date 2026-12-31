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
    if run.workspace_snapshot.get("heads", heads) != heads or not lab.matches(
        run.id, heads
    ):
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


def _verified_age(task, project, run, commits=None, *, check_tree=True):
    try:
        snap = run.workspace_snapshot
        rows = registry.registry(project)
        receipt, heads = snap["staged"], snap["heads"]
        issued = receipt["issued"]
        if not (
            set(snap) == {"binding", "heads", "staged"}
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
            and hmac.compare_digest(
                receipt["tag"], tag(task, project, run, heads, issued)
            )
        ):
            raise ValueError()
        if check_tree:
            for key, row in rows.items():
                path = git.linked(lab.root(), run.id, key, project.id)
                if (
                    lab.git(
                        path, "rev-parse", "refs/heads/" + row.default_target_branch
                    )
                    != heads[key]
                ):
                    raise ValueError()
            if not lab.matches(run.id, {**heads, **(commits or {})}):
                raise ValueError()
        return time.time() - issued
    except Exception:
        pass
    fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")


def verify(task, project, run, commits=None, *, check_tree=True):
    if (
        not 0
        <= _verified_age(task, project, run, commits, check_tree=check_tree)
        <= TTL
    ):
        fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")


def renew(db, task, project, run, revision, command):
    """Relay scope under control-plane locks. Never fetch or change the bound heads."""
    from ..api.control import owner_access, halts
    from ..infra.gitlab import for_project, GenericGitLabAdapter

    try:
        scope = db.info["scope"]
        actor = dict(id=task.owner_user_id, org_id=task.org_id)
        if not (
            scope.role == "relay"
            and scope.matches(task, project, run, revision)
            and run.status in ("PLANNING", "WAITING_PLAN", "RUNNING", "PAUSED")
            and (run.status == "PLANNING") == (command == "PLAN")
            and not task.review_required
            and not halts(db, project)
            and command in ("PLAN", "DEVELOP", "REVIEW")
            and scope.can_dispatch(db, task, project, run, revision, command)
            and scope.allowed(db, actor, project, "DEVELOPER")
        ):
            raise ValueError()
        owner_access(db, actor, task)
        if _verified_age(task, project, run) <= TTL:
            return
        from ..delivery.builtin_gitlab import reject_proxy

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
            git.clean_checkout(lab.root(), project.id, run.id, key, heads[key])
        owner_access(db, actor, task)
        if (
            not scope.matches(task, project, run, revision)
            or not scope.can_dispatch(db, task, project, run, revision, command)
            or not scope.allowed(db, actor, project, "DEVELOPER")
        ):
            raise ValueError()
        _verified_age(task, project, run)
        seal(task, project, run, heads)
        return
    except Exception:
        pass
    fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")
