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
        run.workspace_snapshot,
        heads=heads,
        staged=dict(
            issued=issued,
            tag=tag(task, project, run, heads, issued),
        ),
    )


def verify(task, project, run, commits=None, *, check_tree=True):
    try:
        snap = run.workspace_snapshot
        rows = registry.registry(project)
        receipt, heads = snap["staged"], snap["heads"]
        issued = receipt["issued"]
        if not (
            type(issued) is int
            and 0 <= time.time() - issued <= TTL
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
        return
    except Exception:
        pass
    fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")
