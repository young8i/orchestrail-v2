"""Lease-bound preview RPC. The API never accepts a destination from a caller."""

import base64
import os
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, Request
from pydantic import Field

from ..ai.redaction import contains_credentials
from ..api import engine, lab
from ..runner import preview as managed
from ..api.control import expired, fingerprint
from ..api.errors import fail, install_errors
from ..persistence import models as m
from . import auth, registry, wire

PATHS = ("", "api/order", "api/order/2", "api/order/3", "api/order/4")
RPC = "/internal/preview"


class Command(wire.Input):
    action: Literal["START", "READ"]
    lease_id: wire.LeaseId
    run_id: wire.LeaseId
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    old_lease_id: wire.LeaseId | None = None
    path: str = ""


def rpc(db, run, command):
    if run.dispatch_mode != "TEMPORAL" or not registry.live(db, run):
        raise ValueError()
    n = db.get(m.Node, run.node_id)
    spec = auth.trust(n.id)
    if n.org_id != spec["org_id"] or n.preview_proxy_endpoint != spec["endpoint"]:
        raise ValueError()
    return auth.call(n.id, n.preview_proxy_endpoint, RPC, command.model_dump())


def safe(data):
    value = data.decode("utf-8")
    if lab.SENSITIVE.search(value) or contains_credentials(value):
        fail(422, "QUARANTINE_EVIDENCE_BLOCKED")
    return data


def validate(lease, run):
    if (
        not run
        or not lease
        or lease.run_id != run.id
        or lease.node_id != run.node_id
        or lease.task_id != run.task_id
        or lease.revision_id != run.revision_id
        or lease.status != "READY"
        or not lease.expires_at
        or expired(lease.expires_at)
    ):
        fail(404)


def read(db, run, lease, path):
    validate(lease, run)
    x = db.get(m.Execution, run.id)
    generic = bool(x and x.data.get("real_git"))
    if not managed.valid(path) or (not generic and path not in PATHS):
        fail(404)
    if run.dispatch_mode == "LOCAL_TICK":
        # Offline compatibility is data-only. An absent remote route never
        # causes a local Docker launch or a fallback to another worker.
        if os.getenv("ORCHESTRAIL_DOCKER_IMAGE") or run.node_id != engine.NODE:
            fail(404)
        return resolve(db, run, lease, path, local=True)
    try:
        result = rpc(
            db,
            run,
            Command(
                action="READ",
                run_id=run.id,
                lease_id=lease.id,
                digest=lease.tested_commits_hash,
                path=path,
            ),
        )
        if (
            result["digest"] != lease.tested_commits_hash
            or result["lease_id"] != lease.id
        ):
            raise ValueError()
        data = base64.b64decode(result["content"], validate=True)
    except Exception:
        fail(422, "SNAPSHOT_RESTORE_UNAVAILABLE", missing_items=["node_preview"])
    return managed.check_content(data, path) if generic else safe(data)


def resolve(db, run, lease, path, *, local=False):
    from ..api.lifecycle import restore, snapshot_image

    x = db.get(m.Execution, run.id)
    if x and x.data.get("real_git"):
        service = managed.SERVICES.get(lease.id)
        if not service or x.data["preview_mode"] != "MANAGED_PREVIEW" or not managed.valid(path):
            fail(404)
        if lease.snapshot_manifest_ref.startswith("snap://"):
            restore(db, lease, restart=False)
        elif not any(
            a["lease_id"] == lease.id and a["tested_commits_hash"] == lease.tested_commits_hash
            and fingerprint(a["tested_commits_map"]) == lease.tested_commits_hash
            and a["outcome_category"] == "PASS" for a in x.data["reports"]
        ):
            fail(404)
        return service.read(run.id, lease.tested_commits_hash, path)
    if path not in PATHS:
        fail(404)
    persistent = lease.snapshot_manifest_ref.startswith("snap://")
    if persistent:
        files = restore(db, lease, restart=False)
    else:
        x = db.get(m.Execution, run.id)
        commits = next(
            (
                a["tested_commits_map"]
                for a in x.data["reports"]
                if a["lease_id"] == lease.id
            ),
            None,
        )
        if not commits or fingerprint(commits) != lease.tested_commits_hash:
            fail(404)
        files = engine.files(run.id, commits)
    if "/" + path not in files:
        fail(404)
    expected = safe(files["/" + path])
    if local:
        return expected
    if persistent:
        from ..infra.runtime import DockerRuntimeAdapter

        url = DockerRuntimeAdapter(run.id, lease.id, snapshot_image(db, lease)).port()
        res = httpx.get(url + "/" + path, trust_env=False, follow_redirects=False)
        if res.status_code != 200 or res.content != expected:
            fail(422, "SNAPSHOT_RESTORE_UNAVAILABLE")
    # Test services are ephemeral. Serve their exact immutable bytes from
    # the bound node, without reusing or restarting an acceptance container.
    return expected


def start(db, run, key, commits, old):
    from ..api.lifecycle import restore, manifest, snapshot_image

    if old:
        if (
            old.run_id != run.id
            or old.node_id != run.node_id
            or (
                fingerprint(commits) != old.tested_commits_hash
                or not expired(old.expires_at)
            )
        ):
            raise ValueError()
    if run.dispatch_mode == "TEMPORAL":
        result = rpc(
            db,
            run,
            Command(
                action="START",
                run_id=run.id,
                lease_id=key,
                digest=fingerprint(commits),
                old_lease_id=old.id if old else None,
            ),
        )
        if result["lease_id"] != key or result["manifest"]["commits"] != commits:
            raise ValueError()
        if old:
            snapshot = db.get(
                m.PilotRecord, old.snapshot_manifest_ref.removeprefix("snap://")
            )
            if snapshot.data["manifest"] != result["manifest"]:
                raise ValueError()
        return result["manifest"]
    if os.getenv("ORCHESTRAIL_DOCKER_IMAGE") or run.node_id != engine.NODE:
        raise ValueError()
    x = db.get(m.Execution, run.id)
    if x and x.data.get("real_git"):
        from ..runner.acceptance import start as replay

        return replay(db, run, key, old)
    files = restore(db, old) if old else engine.files(run.id, commits)
    image = snapshot_image(db, old) if old else None
    if image:
        raise ValueError()
    verify_service(key, files, run.id, None)
    return manifest(run.id, commits)


def verify_service(key, files, run_id, image):
    with lab.serve(key, files, run=run_id, keep=True, image=image) as url:
        for path, data in files.items():
            if (
                httpx.get(url + path, trust_env=False, follow_redirects=False)
                .raise_for_status()
                .content
                != data
            ):
                raise ValueError()


def provision(db, run, command):
    from ..api.lifecycle import manifest, restore, snapshot_image
    from ..infra.runtime import DockerRuntimeAdapter

    x = db.get(m.Execution, run.id)
    commits = x.data["commits"]
    if (
        fingerprint(commits) != command.digest
        or db.get(m.TestServiceLeaseRow, command.lease_id)
        or db.get(m.TaskRow, run.task_id).active_run_id != run.id
        or db.get(m.TaskRevisionRow, run.revision_id).delivery_mode != "REAL"
        or x.phase not in ("DELIVERING", "WAITING_ACCEPTANCE")
    ):
        fail(404)
    old = None
    if command.old_lease_id:
        old = db.get(m.TestServiceLeaseRow, command.old_lease_id)
        if (
            not old
            or old.run_id != run.id
            or old.node_id != run.node_id
            or not expired(old.expires_at)
            or old.tested_commits_hash != command.digest
        ):
            fail(404)
    if x.data.get("real_git"):
        from ..runner.acceptance import start as replay

        return dict(lease_id=command.lease_id, manifest=replay(db, run, command.lease_id, old))
    if old:
        files = restore(db, old)
        image = snapshot_image(db, old)
        DockerRuntimeAdapter(run.id, old.id, image).stop()
    else:
        image = os.environ["ORCHESTRAIL_DOCKER_IMAGE"]
        files = engine.files(run.id, commits)
    snap = manifest(run.id, commits, image)
    verify_service(command.lease_id, files, run.id, image)
    return dict(lease_id=command.lease_id, manifest=snap)


def application(factory):
    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False
    )
    app.state.session_factory = factory
    install_errors(app)

    @app.post(RPC)
    def preview(
        body: Command,
        request: Request,
        identity: Annotated[tuple, Depends(auth.identity)],
    ):
        node, spec = identity
        with factory() as db:
            run = db.get(m.TaskRunRow, body.run_id)
            if (
                not run
                or run.dispatch_mode != "TEMPORAL"
                or node != engine.NODE
                or run.node_id != node
                or not registry.live(db, run)
                or db.get(m.TaskRow, run.task_id).org_id != spec["org_id"]
                or not managed.valid(body.path)
                or request.url.query
            ):
                fail(404)
            if scope := db.info.get("scope"):
                task = db.get(m.TaskRow, run.task_id)
                project = db.get(m.ProjectRow, task.project_id)
                revision = db.get(m.TaskRevisionRow, run.revision_id)
                if (body.action != "READ" or not scope.matches(task, project, run, revision)
                        or not project.admission.get("preview")):
                    fail(404)
                from ..api.control import owner_access

                owner_access(db, dict(id=task.owner_user_id, org_id=task.org_id), task)
            if body.action == "START":
                return provision(db, run, body)
            lease = db.get(m.TestServiceLeaseRow, body.lease_id)
            validate(lease, run)
            if body.digest != lease.tested_commits_hash:
                fail(404)
            data = resolve(db, run, lease, body.path)
            return dict(
                content=base64.b64encode(data).decode(),
                digest=body.digest,
                lease_id=lease.id,
            )

    return app
