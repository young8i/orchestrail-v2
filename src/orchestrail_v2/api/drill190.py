"""Explicit per-run scope. No request field, environment switch or production registration."""

from dataclasses import dataclass
import re
from .plans import invalid

FIRST = frozenset(
    {
        "3b6fe38d4721446c9ca52461bca26929",
        "8ccb3a0809e44d91b9635031ee8cb128",
        "bc300ddab8d346e1973817a63bcbd374",
        "6db4028cd069431094d7267416b8dd1b",
    }
)
TARGETS = frozenset(
    "g3-190-2471-" + case
    for case in ("receipt", "merged", "closed", "external", "expiry", "advance")
)
REPOS = frozenset(("order-api", "shop-web"))


@dataclass(frozen=True)
class Scope:
    task: str
    revision: str
    run: str
    target: str

    def __post_init__(self):
        ids = {self.task, self.revision, self.run}
        if (
            len(ids) != 3
            or ids & FIRST
            or self.target not in TARGETS
            or not all(re.fullmatch("[0-9a-f]{32}", v) for v in ids)
        ):
            raise ValueError("invalid isolated scope")

    @property
    def node(self):
        return self.target

    def check(self, t, r, keys):
        if (
            t.project_id != "mall-core"
            or t.owner_user_id != "wang"
            or t.title != "mn01 G3 190-2471"
            or t.id != self.task
            or t.current_revision_id != self.revision
            or r.id != self.run
            or r.task_id != self.task
            or r.revision_id != self.revision
            or r.node_id != self.node
            or set(keys) != REPOS
        ):
            invalid()

    def pair(self, run, a, plan):
        if (
            run != self.run
            or a.task_id != self.task
            or a.revision_id != self.revision
            or not re.fullmatch("[a-f0-9]{32}", a.delivery_id or "")
            or a.delivery_id in FIRST
            or a.repo_key not in REPOS
            or not plan
            or a.action_kind != plan.get("action_kind")
            or plan.get("repo_key") != a.repo_key
            or a.target_branch != self.target
            or plan.get("target_branch") != self.target
            or not re.fullmatch("[a-f0-9]{40}", a.target_head or "")
            or a.target_head != plan.get("frozen_target_head")
            or a.tested_commit != plan.get("tested_commit")
            or not re.fullmatch("[a-f0-9]{40}", a.tested_commit)
            or not re.fullmatch(
                "orchestrail/" + self.run + "-[1-9][0-9]*",
                plan.get("source_branch") or "",
            )
            or a.previous_mr_ref != plan.get("previous_mr_ref")
            or any(
                v is not None and not re.fullmatch("!(?:[2-9]|[1-9][0-9]+)", v)
                for v in (a.previous_mr_ref, a.mr_ref, a.verified_mr_ref)
            )
        ):
            invalid()


def scope(git):
    value = getattr(git, "drill190", None)
    if value is not None and type(value) is not Scope:
        invalid()
    return value


def target(git):
    value = scope(git)
    return value.target if value else "main"


def check_request(git, req, kind, previous):
    """Reject a mismatched destination before handing the effect to Git or HTTP."""
    from . import lab

    drill = scope(git)
    if not drill:
        if (
            req.target_branch in TARGETS
            or getattr(req, "frozen_target_head", None) is not None
        ):
            invalid()
        return
    key = req.repo_key
    if (
        key not in REPOS
        or req.task_id != drill.task
        or req.revision_id != drill.revision
        or req.delivery_id in FIRST
        or not re.fullmatch("[0-9a-f]{32}", req.delivery_id or "")
        or req.target_branch != drill.target
        or kind not in ("PUSH", "MR")
        or not re.fullmatch(
            "orchestrail/" + drill.run + "-[1-9][0-9]*", req.source_branch
        )
        or not re.fullmatch("[a-f0-9]{40}", req.frozen_target_head or "")
        or not re.fullmatch("[a-f0-9]{40}", req.tested_commit_sha or "")
        or req.worktree_path != str(lab.tree(drill.run, key))
        or (
            previous is not None
            and not re.fullmatch("!(?:[2-9]|[1-9][0-9]+)", previous)
        )
    ):
        invalid()
    if getattr(git, "live", False):
        if (
            git.base != "https://127.0.0.1:19443"
            or req.gitlab_project_path != "mall-core/" + key
            or req.remote_url != git.base + "/mall-core/" + key + ".git"
            or git.projects[key]["path"] != req.gitlab_project_path
            or git.admin_check != "statistics-403"
            or set(git.projects) != REPOS
        ):
            invalid()
        git.credentials(key, "wang")
    elif req.gitlab_project_path != drill.run + "/" + key or req.remote_url != str(
        git.bare(drill.run, key)
    ):
        invalid()
    if git.head(drill.run, key, drill.target) != req.frozen_target_head:
        invalid()


def isolated(factory):
    """A scoped runner may never use the pilot's original DB, node, queue or lab."""
    from pathlib import Path
    import os
    import tempfile
    from . import engine
    from .local_gitlab import LocalGitLab

    git = getattr(factory, "kw", {}).get("info", {}).get("pilot")
    drill = scope(git)
    if not drill:
        url = getattr(getattr(factory, "kw", {}).get("bind"), "url", None)
        if (
            engine.NODE.startswith("g3-190-")
            or os.getenv("ORCHESTRAIL_TEMPORAL_TASK_QUEUE", "").startswith("g3-190-")
            or (url and (url.database or "").startswith("ot190_2471_"))
        ):
            invalid()
        return None
    url = factory.kw["bind"].url
    if not os.getenv("ORCHESTRAIL_LAB"):
        invalid()
    root = Path(os.environ["ORCHESTRAIL_LAB"]).resolve()
    if (
        engine.NODE != drill.node
        or root.name != drill.node
        or os.environ.get("ORCHESTRAIL_TEMPORAL_TASK_QUEUE") != drill.node
    ):
        invalid()
    if type(git) is LocalGitLab:
        path = (
            url.database
            if url.get_backend_name() == "sqlite"
            else url.query.get("host")
        )
        if (
            url.host
            or not path
            or not all(
                any(
                    base.resolve() in item.parents
                    for base in (Path("/tmp"), Path(tempfile.gettempdir()))
                )
                for item in (Path(path).resolve(), root)
            )
        ):
            invalid()
    else:
        if (
            not getattr(git, "live", False)
            or url.get_backend_name() != "postgresql"
            or url.host != "127.0.0.1"
            or not endpoint(url, drill.target)
            or root.parent.name != "isolated-190"
            or os.getenv("ORCHESTRAIL_ENV") != "production"
            or os.getenv("ORCHESTRAIL_ALLOW_SANDBOX_AUTH") == "true"
        ):
            invalid()
    return drill


def pending(factory, drill):
    """Never run global lease maintenance, purge or unfiltered outbox dispatch."""
    from sqlalchemy import select
    from ..persistence import models as m
    from . import engine

    with factory() as db:
        t = db.get(m.TaskRow, drill.task)
        r = db.get(m.TaskRunRow, drill.run)
        if not t or not r or t.active_run_id != drill.run:
            return []
        if (
            t.owner_user_id != "wang"
            or t.title != "mn01 G3 190-2471"
            or t.project_id != "mall-core"
            or t.current_revision_id != drill.revision
            or r.task_id != t.id
            or r.revision_id != drill.revision
        ):
            invalid()
        commands = db.scalars(
            select(m.OutboxRow.id)
            .filter_by(task_id=t.id, run_id=r.id, dispatch_status="PENDING")
            .where(m.OutboxRow.command_type.in_(("PLAN", "DEVELOP")))
        ).all()
        version = t.state_version
        ready = r.node_id == drill.node and r.status in ("RUNNING", "CANCELLING")
    engine.heartbeat(factory)
    if commands:
        return [dict(command=c) for c in commands]
    return [dict(run_id=drill.run, expected=version)] if ready else []


def bind(factory, drill):
    """Called once before the dedicated process accepts work. Never configure a shared worker."""
    import json
    from ..persistence import models as m

    git = factory.kw["info"]["pilot"]
    if not git or scope(git) or type(drill) is not Scope:
        invalid()
    git.drill190 = drill
    try:
        isolated(factory)
        with factory() as db:
            t = db.get(m.TaskRow, drill.task)
            r = db.get(m.TaskRunRow, drill.run)
            p = db.get(m.ProjectRow, "mall-core")
            if (
                not t
                or not r
                or not p
                or r.task_id != drill.task
                or t.active_run_id != drill.run
                or r.revision_id != drill.revision
                or t.current_revision_id != drill.revision
                or t.project_id != p.id
                or t.owner_user_id != "wang"
                or t.title != "mn01 G3 190-2471"
                or db.get(m.TaskRevisionRow, drill.revision).delivery_mode != "REAL"
            ):
                invalid()
            configured = [x for x in json.loads(p.repos_json) if x["repo_key"] in REPOS]
            if (
                len(configured) != 2
                or {x["repo_key"] for x in configured} != REPOS
                or any(
                    x.get("node") != drill.node
                    or x.get("target_branch") != drill.target
                    for x in configured
                )
            ):
                invalid()
    except BaseException:
        del git.drill190
        raise


def database(target):
    if target not in TARGETS:
        raise ValueError("unknown deployment")
    return "ot190_2471_" + target.split("-")[-1]


def endpoint(url, target):
    return (
        url.drivername == "postgresql+psycopg"
        and url.host == "127.0.0.1"
        and url.port == 15433
        and not url.query
        and url.database == database(target)
    )


def submitted(factory, target):
    """Derive identity from the only submitted task. Never accept IDs from a client."""
    from sqlalchemy import select
    from ..persistence import models as m

    database(target)
    with factory() as db:
        tasks = db.scalars(select(m.TaskRow).limit(2)).all()
        if not tasks:
            return None
        if len(tasks) != 1:
            invalid()
        task = tasks[0]
        if not task.active_run_id:
            return None
        result = Scope(task.id, task.current_revision_id, task.active_run_id, target)
    bind(factory, result)
    return result
