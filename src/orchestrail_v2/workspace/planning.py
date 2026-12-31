"""Freeze the checkout before the existing planner claim and reuse it through review."""

from ..api import lab
from ..api.errors import fail
from . import changes, git, registry


def context(project, run, keys, *, task=None):
    if not registry.real(project):
        return dict(repos={k: (lab.TEMPLATE / k / lab.FILES[k]).read_text() for k in keys})
    from ..api.engine import NODE

    snapshot = run.workspace_snapshot
    if not snapshot or snapshot["binding"] != registry.binding(project):
        fail(409, "APPROVAL_BINDING_INVALIDATED")
    rows = registry.registry(project)
    if {r.node_selector for r in rows.values()} != {NODE}:
        fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="NODE_SELECTION")
    staged = run.dispatch_mode == "TEMPORAL"
    if staged:
        from .staging import verify

        verify(task, project, run)
    files, integration, heads = {}, {}, {}
    for key, repo in rows.items():
        path = (git.linked(lab.root(), run.id, key, project.id) if staged
                else git.prepare(lab.root(), project, run.id, key))
        heads[key] = lab.git(path, "rev-parse", "HEAD")
        (files if repo.modifiable else integration)[key] = changes.sample(path, 32768 // len(rows))
    if (
        set(files) != set(keys)
        or snapshot.get("heads", heads) != heads
        or not lab.matches(run.id, heads)
    ):
        fail(409, "AI_FENCE_REJECTED")
    run.workspace_snapshot = dict(snapshot, heads=heads)
    return dict(repos=files, integration_only=integration, workspace_kind=registry.REAL)


def scope(project, run, keys):
    rows = registry.registry(project)
    result = dict(
        target_branches={k: rows[k].default_target_branch for k in keys},
        preview_mode=registry.preview_mode(project),
        real_git=registry.real(project),
    )
    if result["real_git"]:
        snap = run.workspace_snapshot or {}
        if (
            snap.get("binding") != registry.binding(project)
            or not set(keys) <= snap.get("heads", {}).keys()
        ):
            fail(409, "APPROVAL_BINDING_INVALIDATED")
        result.update(
            registry_binding=snap["binding"],
            heads={k: snap["heads"][k] for k in keys},
            integration_heads={k: v for k, v in snap["heads"].items() if k not in keys},
        )
    else:
        result["heads"] = {}
    return result


def code_context(run, data):
    heads = data["commits"] or data["heads"]
    if not lab.matches(run.id, heads) or not lab.matches(run.id, data["integration_heads"]):
        raise ValueError("workspace drift")
    entries = {}
    for key in data["keys"]:
        files = changes.sample(lab.tree(run.id, key), 32768 // len(heads))
        entries[key] = dict(entries=files)
    return dict(files=entries, workspace_kind=registry.REAL, page=None)


def manifest(run, commits):
    return {
        k: lab.git(lab.tree(run, k), "rev-parse", sha + "^{tree}") for k, sha in commits.items()
    }
