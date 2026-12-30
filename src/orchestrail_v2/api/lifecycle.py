"""Acceptance snapshots, reminders and evidence deadlines."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import os
from ..infra.runtime import SERVER
from ..workspace.registry import HEADLESS, MANAGED
from sqlalchemy import select, update
from orchestrail_v2.persistence import models as m
from . import engine as e, lab
from .control import as_utc, event, expired, fingerprint, uid
from .errors import fail
from .pilot import iso


def record(db, t, kind, **data):
    key = uid()
    db.add(m.PilotRecord(id=key, task_id=t.id, kind=kind, data=data))
    return key


def signal(db, t, lease):
    if (lease.workspace_metadata or {}).get("preview_mode") == HEADLESS:
        return event(db, t, "无预览验收状态更新", False)
    event(
        db,
        t,
        "验收服务状态更新",
        False,
        notice=dict(
            event="acceptance_lease_updated",
            data=dict(
                lease_id=lease.id,
                status=lease.status,
                ready_at=iso(lease.ready_at),
                expires_at=iso(lease.expires_at),
            ),
        ),
    )


def snapshot_image(db, lease):
    return (
        db.get(m.PilotRecord, lease.snapshot_manifest_ref.removeprefix("snap://"))
        .data["manifest"]
        .get("runtime")
    )


def stop(db, lease):
    # Never perform a destructive remote call inside the decision transaction.
    # The bound node reaps stopped/expired leases after the DB commit.
    lease.status = "STOPPED"


def manifest(run, commits, image=None, *, workspace=None):
    if workspace and workspace.get("real_git"):
        from ..workspace.planning import manifest as trees

        return dict(commits=commits, runtime=None, preview_mode=workspace["preview_mode"],
                    config=workspace["registry_binding"], trees=trees(run, commits))
    files = e.files(run, commits)
    return dict(
        commits=commits,
        image=lab.digest(files["/"]),
        runtime=image,
        config=fingerprint([image or "loopback", SERVER if image else "", e.NODE, lab.FILES]),
        test_data=fingerprint(
            {k: lab.digest(v) for k, v in files.items() if k.startswith("/api/")}
        ),
    )


def restore(db, lease, *, restart=True):
    item = db.get(m.PilotRecord, lease.snapshot_manifest_ref.removeprefix("snap://"))
    r = db.get(m.TaskRunRow, lease.run_id)
    p = db.get(m.ProjectRow, db.get(m.TaskRow, lease.task_id).project_id)
    try:
        if (
            not item
            or lease.endpoint_token_hash
            != fingerprint([lease.id, lease.snapshot_manifest_ref, item.data])
            or item.kind != "SNAPSHOT"
            or item.task_id != lease.task_id
            or item.data["run"] != r.id
            or lease.node_id != e.NODE
            or not e.online(db, r)
        ):
            raise ValueError()
        snap = item.data["manifest"]
        commits = snap["commits"]
        if snap.get("preview_mode"):
            from ..workspace.registry import binding

            x = db.get(m.Execution, r.id)
            if (not x or binding(p) != snap["config"] or fingerprint(commits) != lease.tested_commits_hash
                or manifest(r.id, commits, workspace=x.data) != snap or not lab.matches(r.id, commits)):
                raise ValueError()
            return snap
        if (
            not lease.snapshot_manifest_ref.startswith("snap://")
            or bool(snap["runtime"]) != bool(os.getenv("ORCHESTRAIL_DOCKER_IMAGE"))
            or fingerprint(commits) != lease.tested_commits_hash
            or manifest(r.id, commits, snap["runtime"]) != snap
        ):
            raise ValueError()
        if restart and (item.data["shared"] or (p.admission or {}).get("shared_external_db")):
            raise ValueError()
        return e.files(r.id, commits)
    except Exception:
        fail(
            422,
            "SNAPSHOT_RESTORE_UNAVAILABLE",
            lease_id=lease.id,
            snapshot_manifest_ref=lease.snapshot_manifest_ref,
            missing_items=["node_or_snapshot_data"],
        )


def provision(db, t, d, old=None):
    x = db.get(m.Execution, d.run_id)
    commits = x.data["commits"]
    key = uid()
    from ..node.preview import start

    run = db.get(m.TaskRunRow, d.run_id)
    mode = x.data.get("preview_mode", MANAGED)
    if old and mode == HEADLESS:
        fail(422, "SNAPSHOT_RESTORE_UNAVAILABLE", missing_items=["managed_preview"])
    try:
        snapshot_data = (
            dict(commits=commits, config=x.data["registry_binding"], preview_mode=HEADLESS, runtime=None)
            if mode == HEADLESS else start(db, run, key, commits, old)
        )
    except Exception:
        fail(
            422, "SNAPSHOT_RESTORE_UNAVAILABLE",
            lease_id=old.id if old else key, missing_items=["node_or_snapshot_data"],
        )
    ref = old.snapshot_manifest_ref if old else "snap://" + record(
        db, t, "SNAPSHOT", run=d.run_id, manifest=snapshot_data,
        shared=bool((db.get(m.ProjectRow, t.project_id).admission or {}).get("shared_external_db")),
    )
    db.flush()
    snapshot = db.get(m.PilotRecord, ref.removeprefix("snap://"))
    now = m.utcnow()
    lease = m.TestServiceLeaseRow(
        id=key,
        task_id=t.id,
        run_id=d.run_id,
        revision_id=t.current_revision_id,
        node_id=run.node_id,
        tested_commits_hash=fingerprint(commits),
        snapshot_manifest_ref=ref,
        endpoint_token_hash=fingerprint([key, ref, snapshot.data]),
        status="READY",
        workspace_metadata=dict(
            preview_mode=mode,
            target_branches={k: item.get("target_branch", x.data.get("target_branches", {}).get(k))
                             for k, item in d.context["plan"].items()},
        ),
        # A headless record has no clock. Timed leases retain their exact 24h invariant.
        ready_at=None if mode == HEADLESS else now,
        expires_at=None if mode == HEADLESS else now + timedelta(days=1),
    )
    db.add(lease)
    d.context = dict(d.context, lease=key)
    signal(db, t, lease)
    return lease


def preview(lease):
    stopped = expired(lease.expires_at)
    metadata = lease.workspace_metadata or {}
    if metadata.get("preview_mode") == HEADLESS:
        return dict(
            workspace_metadata=metadata, lease_id=lease.id, status="NOT_APPLICABLE",
            preview_path=None, can_restart=False, remaining_seconds=0, restore_unavailable_reason=None,
            tested_commits_hash=lease.tested_commits_hash, snapshot_manifest_ref=lease.snapshot_manifest_ref,
            ready_at="", expires_at="",
        )
    return dict(
        workspace_metadata=metadata,
        lease_id=lease.id,
        status="STOPPED_EXPIRED" if stopped else lease.status,
        preview_path=f"/preview/{lease.id}/",
        tested_commits_hash=lease.tested_commits_hash,
        snapshot_manifest_ref=lease.snapshot_manifest_ref,
        ready_at=iso(lease.ready_at),
        expires_at=iso(lease.expires_at),
        remaining_seconds=max(0, int((as_utc(lease.expires_at) - m.utcnow()).total_seconds())),
        can_restart=stopped,
        restore_unavailable_reason=None,
    )


def overdue(d):
    since = d.context["waiting_since"]
    tz = ZoneInfo("Asia/Shanghai")
    days = (
        m.utcnow().astimezone(tz).date() - datetime.fromisoformat(since).astimezone(tz).date()
    ).days
    return dict(
        waiting_since=since,
        days_elapsed=days,
        reminder_stage=next((f"DAY_{day}" for day in [10, 5, 2] if days >= day), "NONE"),
        is_overdue=days >= 10,
    )


def retention(db, t):
    row = db.scalar(
        select(m.PilotRecord)
        .filter_by(task_id=t.id, kind="RETENTION")
        .order_by(m.PilotRecord.created.desc())
    )
    data = (
        dict(row.data)
        if row
        else dict(closed_at=None, user_access_until=None, audit_retain_until=None)
    )
    policy = data.pop("policy_source", "DEFAULT_90D_365D")
    return dict(
        task_id=t.id,
        closure_state=t.closure_state,
        **data,
        user_access_expired=bool(
            row and expired(datetime.fromisoformat(data["user_access_until"]))
        ),
        audit_hold=bool((db.get(m.ProjectRow, t.project_id).admission or {}).get("audit_hold")),
        policy_source=policy,
    )


def deadlines(db, t):
    now = m.utcnow()
    config = (db.get(m.ProjectRow, t.project_id).admission or {}).get("retention_days", {})
    user_days, audit_days = config.get("owner", 90), config.get("audit", 365)
    if not 0 < user_days <= audit_days:
        fail(422, missing_items=["retention_days"])
    owner = now + timedelta(days=user_days)
    audit = now + timedelta(days=audit_days)
    record(
        db,
        t,
        "RETENTION",
        closed_at=iso(now),
        policy_source="PROJECT_OVERRIDE" if config else "DEFAULT_90D_365D",
        user_access_until=iso(owner),
        audit_retain_until=iso(audit),
    )
    db.execute(
        update(m.ArtifactRow)
        .filter_by(task_id=t.id, revision_id=t.current_revision_id)
        .values(user_access_until=owner, audit_retain_until=audit)
    )


def close(db, t, d, status):
    deadlines(db, t)
    t.closure_state = status
    db.get(m.TaskRunRow, d.run_id).status = "COMPLETED" if status == "COMPLETED" else "FAILED"
    t.active_run_id = None
    e.transition(db, t, db.get(m.Execution, d.run_id), status)


def maintenance(db):
    from ..runner.preview import reap
    from ..workspace.maintenance import collect

    reap(db)
    collect(db, e.NODE)
    for t in db.scalars(
        select(m.TaskRow)
        .filter_by(stage_label="WAITING_ACCEPTANCE")
        .with_for_update(skip_locked=True)
    ):
        x = db.get(m.Execution, t.active_run_id)
        if not x or not x.data.get("delivery"):
            continue
        d = db.get(m.DeliveryRow, x.data["delivery"])
        lease = db.get(m.TestServiceLeaseRow, d.context["lease"])
        if lease.status == "READY" and expired(lease.expires_at):
            stop(db, lease)
            lease.status = "STOPPED_EXPIRED"
            signal(db, t, lease)
        days = overdue(d)["days_elapsed"]
        for day in (2, 5, 10):
            if days >= day and d.context.get("reminded", 0) < day:
                d.context = dict(d.context, reminded=day)
                record(db, t, "REMINDER", owner=t.owner_user_id, day=day, delivery=d.id)
                event(db, t, f"待验收第 {day} 日提醒", False)
    for a in db.scalars(
        select(m.ArtifactRow)
        .where(
            m.ArtifactRow.audit_retain_until < m.utcnow(),
            m.ArtifactRow.storage_bucket == "evidence-clean",
            m.ArtifactRow.object_key.is_not(None),
        )
        .with_for_update(skip_locked=True)
    ):
        t = db.get(m.TaskRow, a.task_id)
        if t.closure_state == "OPEN" and a.revision_id == t.current_revision_id:
            continue
        if not retention(db, t)["audit_hold"]:
            lab.blob(a.storage_bucket, a.object_key, delete=True)
            a.object_key = None
