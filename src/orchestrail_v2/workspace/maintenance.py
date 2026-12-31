"""Reap this node's settled runs only. Never reclaim paused or fenced work."""

import contextlib
import subprocess
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select

from ..api import lab
from ..api.control import expired
from ..persistence import models as m
from . import git
from .platform import child, indirect, remove_tree


def collect(db, node):
    root = lab.root()
    if not child(root, "runs").exists():
        return
    query = (
        select(m.TaskRunRow, m.TaskRow)
        .join(m.TaskRow, m.TaskRunRow.task_id == m.TaskRow.id)
        .where(
            m.TaskRunRow.node_id == node,
            m.TaskRunRow.status.in_(("COMPLETED", "CANCELLED", "FAILED")),
        )
    )
    for run, task in db.execute(query):
        scope = db.info.get("scope")
        if scope and (run.temporal_namespace != scope.namespace or run.dispatch_mode != "TEMPORAL"
                      or task.org_id != scope.org or node != scope.node):
            continue
        snap = run.workspace_snapshot
        if not snap or task.active_run_id == run.id:
            continue
        location = child(root, "runs/" + run.id)
        if not location.exists() or indirect(location):
            continue
        if task.closure_state == "OPEN" and not expired(task.updated_at + timedelta(hours=24)):
            continue
        if db.scalar(
            select(m.TestServiceLeaseRow.id).where(
                m.TestServiceLeaseRow.run_id == run.id,
                m.TestServiceLeaseRow.status.in_(("READY", "HANDOFF")),
                m.TestServiceLeaseRow.expires_at > m.utcnow(),
            )
        ):
            continue
        with contextlib.suppress(HTTPException, OSError, ValueError, subprocess.SubprocessError):
            keys = snap.get("heads") or {
                child_path.name
                for child_path in location.iterdir()
                if child_path.is_dir() and not child_path.name.startswith(".")
            }
            for key in keys:
                git.remove(root, task.project_id, run.id, key)
            remove_tree(location)
