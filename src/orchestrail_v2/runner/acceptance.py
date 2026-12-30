"""Managed preview replay on the same node, bound to the last passing round."""

from ..api import lab
from ..api.control import fingerprint
from ..api.errors import fail
from ..persistence import models as m
from ..workspace.registry import MANAGED, binding
from . import preview
from .process import execute
from .profile import profile


def start(db, run, lease_id, old=None):
    from ..api.lifecycle import manifest, restore

    x = db.get(m.Execution, run.id)
    task = db.get(m.TaskRow, run.task_id)
    project = db.get(m.ProjectRow, task.project_id)
    data = x.data
    digest = fingerprint(data["commits"])
    if (
        task.active_run_id != run.id
        or data["preview_mode"] != MANAGED
        or data["registry_binding"] != binding(project)
        or not data["reports"]
        or data["reports"][-1]["outcome_category"] != "PASS"
        or data["reports"][-1]["tested_commits_hash"] != digest
        or not lab.matches(run.id, data["commits"])
        or not lab.matches(run.id, data["integration_heads"])
    ):
        fail(422, "SNAPSHOT_RESTORE_UNAVAILABLE")
    snap = manifest(run.id, data["commits"], workspace=data)
    if old:
        if restore(db, old) != snap:
            fail(422, "SNAPSHOT_RESTORE_UNAVAILABLE")
        preview.release(old.id)
    service = None
    try:
        for command in profile(project).steps:
            if not command.slot.startswith("preview_"):
                continue
            outcome = execute(
                project,
                lab.tree(run.id, command.repo_key),
                command,
                port=service.process.port if service else None,
            )
            if outcome.status != "PASS":
                fail(422, "SNAPSHOT_RESTORE_UNAVAILABLE")
            if outcome.service:
                service = preview.attach(lease_id, outcome.service, run.id, digest, session=db)
        if not service or not service.read(run.id, digest, ""):
            fail(422, "SNAPSHOT_RESTORE_UNAVAILABLE")
        return snap
    except BaseException:
        if service:
            preview.release(lease_id)
        raise
