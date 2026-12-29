import os
import httpx
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import select

from orchestrail_v2.persistence import models as m

from . import engine, lab
from . import inputs as i
from .auth import assert_task_read_access, roles
from .control import WRITE, Tx, event, expired, fingerprint, uid
from .errors import fail
from .execution import Actor
from .plans import invalid
from .wave2_types import QuarantineDetail, CopyResult
from fastapi.responses import JSONResponse

router = APIRouter(responses=WRITE)
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; sandbox",
    "X-Download-Options": "noopen",
    "Content-Disposition": "inline",
}


class Copy(i.Input):
    replacement_artifact_id: i.Id
    step_id: i.Text
    tested_commits_hash: i.Text
    passed: i.StrictBool
    review_note: i.Text


@router.get(
    "/preview/{lease_id}/{path:path}",
    response_class=Response,
    responses={200: {"content": {"text/html": {}, "application/json": {}}}},
)
def preview(lease_id: i.Id, path: str, request: Request, actor: Actor):
    with request.app.state.session_factory() as db:
        lease = db.get(m.TestServiceLeaseRow, lease_id)
        if (
            not lease
            or lease.status != "READY"
            or expired(lease.expires_at)
            or path not in ("", "api/order", "api/order/2", "api/order/3", "api/order/4")
        ):
            fail(404)
        t, owner = assert_task_read_access(db, actor, lease.task_id)
        if not owner:
            fail(403)
        x = db.get(m.Execution, lease.run_id)
        if (
            lease.node_id != engine.NODE
            or not x
            or not engine.online(db, db.get(m.TaskRunRow, lease.run_id))
        ):
            fail(404)
        if path.startswith("api/order/") and not lease.snapshot_manifest_ref.startswith("snap://"):
            fail(404)
        if lease.snapshot_manifest_ref.startswith("snap://"):
            from .lifecycle import restore, snapshot_image
            from .control import owner_access

            owner_access(db, actor, t)
            if not request.app.state.pilot or not (
                db.get(m.ProjectRow, t.project_id).admission or {}
            ).get("preview", True):
                fail(403, "ACCEPTANCE_ACCESS_MISSING", missing_access_items=["preview"])
            files = restore(db, lease, restart=False)
            if "/" + path not in files:
                fail(404)
            with lab.serve(
                lease.id, files, run=lease.run_id, existing=True, image=snapshot_image(db, lease)
            ) as url:
                res = httpx.get(url + "/" + path, trust_env=False, follow_redirects=False)
            if res.content != files["/" + path] or lab.SENSITIVE.search(res.text):
                fail(422, "QUARANTINE_EVIDENCE_BLOCKED")
            return Response(res.content, media_type=res.headers["content-type"], headers=HEADERS)
        commits = next(
            (a["tested_commits_map"] for a in x.data["reports"] if a["lease_id"] == lease_id), None
        )
        if not commits or fingerprint(commits) != lease.tested_commits_hash:
            fail(404)
        with lab.serve(lease.id, engine.files(lease.run_id, commits), run=lease.run_id) as url:
            res = httpx.get(url + "/" + path, trust_env=False, follow_redirects=False)
        if lab.SENSITIVE.search(res.text):
            fail(422, "QUARANTINE_EVIDENCE_BLOCKED")
        return Response(res.content, media_type=res.headers["content-type"], headers=HEADERS)


def read(a):
    raw = lab.blob(a.storage_bucket, a.object_key)
    if lab.digest(raw) != a.sha256:
        invalid()
    return raw


@router.get(
    "/v2/evidence/{artifact_id}",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
def clean(artifact_id: i.Id, request: Request, actor: Actor):
    with request.app.state.session_factory() as db:
        a = db.get(m.ArtifactRow, artifact_id)
        if (
            not a
            or a.storage_bucket != "evidence-clean"
            or a.sanitization_status != "CLEAN"
            or not a.object_key
        ):
            fail(404)
        from .lifecycle import retention

        t = db.get(m.TaskRow, a.task_id)
        history = retention(db, t)
        if actor["id"] == t.owner_user_id and not (
            db.get(m.ProjectRow, t.project_id).admission or {}
        ).get("report", True):
            fail(403, "ACCEPTANCE_ACCESS_MISSING", missing_access_items=["report"])
        if "AUDITOR" not in roles(db, actor, t.project_id) or actor["org_id"] != t.org_id:
            assert_task_read_access(db, actor, a.task_id)
            if expired(a.user_access_until):
                if history["closed_at"]:
                    fail(403, "EVIDENCE_RETENTION_EXPIRED", **history)
                fail(404)
        elif expired(a.audit_retain_until) and not history["audit_hold"]:
            fail(404)
        return Response(read(a), media_type="image/png", headers=HEADERS)


class RestrictedArtifact(BaseModel):
    artifact_id: str
    task_id: str
    step_id: str
    tested_commits_hash: str


@router.get("/v2/quarantine")
def queue(request: Request, actor: Actor) -> list[RestrictedArtifact]:
    with request.app.state.session_factory() as db:
        if "INDEPENDENT_SECURITY" not in roles(db, actor):
            fail(403, "ROLE_FORBIDDEN")
        role = m.ProjectRoleRow

        def projects(name):
            return select(role.project_id).filter_by(role=name, user_id=actor["id"])

        a, t = m.ArtifactRow, m.TaskRow
        query = (
            select(a)
            .join(t, t.id == a.task_id)
            .where(
                a.org_id == actor["org_id"],
                a.sanitization_status == "QUARANTINED",
                a.storage_bucket == "evidence-quarantine",
                t.owner_user_id != actor["id"],
                t.project_id.in_(projects("INDEPENDENT_SECURITY")),
                ~t.project_id.in_(projects("DEVELOPER")),
            )
        )
        return [
            RestrictedArtifact(
                artifact_id=row.id,
                task_id=row.task_id,
                step_id=row.step_id,
                tested_commits_hash=row.tested_commits_hash,
            )
            for row in db.scalars(query)
        ]


@router.get(
    "/v2/quarantine/{artifact_id}",
    response_model=QuarantineDetail,
    responses={
        200: {
            "content": {"image/png": {}},
            "headers": {
                name: {"schema": {"type": "string", "const": value}}
                for name, value in HEADERS.items()
            },
        }
    },
)
def quarantine(artifact_id: i.Id, request: Request, actor: Actor, copy: bool = False):
    with request.app.state.session_factory.begin() as db:
        a = db.get(m.ArtifactRow, artifact_id, with_for_update={"read": True})
        if not a or a.org_id != actor["org_id"] or a.sanitization_status != "QUARANTINED":
            fail(404)
        t = db.get(m.TaskRow, a.task_id)
        assigned = roles(db, actor, t.project_id)
        if t.owner_user_id == actor["id"] or "DEVELOPER" in assigned:
            fail(403, "QUARANTINE_OWNER_FORBIDDEN")
        if "INDEPENDENT_SECURITY" not in assigned:
            fail(403, "ROLE_FORBIDDEN")
        if a.storage_bucket != "evidence-quarantine":
            fail(404)
        from ..infra import storage

        if os.getenv("ORCHESTRAIL_MINIO") and storage.restricted() == copy:
            # The clean process may never return originals. The isolated
            # service cannot open a clean replacement even with a valid session.
            fail(403, "ROLE_FORBIDDEN")
        db.add(
            m.AuditRow(
                org_id=t.org_id,
                operation_id=uid(),
                actor_id=actor["id"],
                project_id=t.project_id,
                task_id=t.id,
                action="quarantine-copy-read" if copy else "quarantine-read",
                record=dict(artifact_id=a.id),
            )
        )
        replacement = db.scalar(
            select(m.ArtifactRow.id).filter_by(
                run_id=a.run_id,
                step_id=a.step_id,
                tested_commits_hash=a.tested_commits_hash,
                sanitization_status="CLEAN",
            )
        )
        if copy:
            if not replacement:
                fail(404)
            b = db.get(m.ArtifactRow, replacement)
            if b.storage_bucket != "evidence-clean" or expired(b.user_access_until):
                fail(404)
            return Response(read(b), media_type="image/png", headers=HEADERS)
        from urllib.parse import quote

        return JSONResponse(
            QuarantineDetail(
                artifact_id=a.id,
                task_id=t.id,
                run_id=a.run_id,
                step_id=a.step_id,
                tested_commits_hash=a.tested_commits_hash,
                sanitization_reason="自动扫描命中敏感字段",
                sensitive_categories=["SENSITIVE_TEXT"],
                restricted_preview_text=read(a).decode("utf8"),
                replacement_artifact_id=replacement,
                replacement_summary="同提交同步骤脱敏截图" if replacement else None,
                status="PENDING_REVIEW",
                cache_control="no-store",
            ).model_dump(),
            headers={
                **HEADERS,
                "X-Step-Id": quote(a.step_id, safe=""),
                "X-Tested-Commits-Hash": a.tested_commits_hash,
                "X-Replacement-Artifact-Id": replacement or "",
            },
        )


@router.post("/v2/quarantine/{artifact_id}/verify-copy")
def verify_copy(artifact_id: i.Id, body: Copy, w: Tx) -> CopyResult:
    with w.request.app.state.session_factory() as db:
        task = db.scalar(select(m.ArtifactRow.task_id).filter_by(id=artifact_id, org_id=w.org))
        if not task:
            fail(404)

    def apply():
        a = w.db.get(m.ArtifactRow, artifact_id, with_for_update=True)
        b = w.db.get(m.ArtifactRow, body.replacement_artifact_id)
        if (
            not b
            or a.sanitization_status != "QUARANTINED"
            or b.sanitization_status != "CLEAN"
            or b.storage_bucket != "evidence-clean"
            or expired(b.user_access_until)
            or a.run_id != b.run_id
            or a.step_id != body.step_id
            or b.step_id != a.step_id
            or a.tested_commits_hash != body.tested_commits_hash
            or a.tested_commits_hash != b.tested_commits_hash
        ):
            invalid()
        read(b)
        if body.passed:
            a.sanitization_status = "REPLACED"
        event(w.db, w.task, "隔离材料复查")
        return dict(
            artifact_id=a.id,
            passed=body.passed,
            verified=body.passed,
            status="VERIFIED_REPLACED" if body.passed else "KEPT_QUARANTINED",
            operation_id=w.key,
        )

    return w.run("verify-copy", body, apply, task_id=task)


def purge_replaced(db):
    for row in db.scalars(
        select(m.ArtifactRow)
        .filter_by(sanitization_status="REPLACED", storage_bucket="evidence-quarantine")
        .where(m.ArtifactRow.object_key.is_not(None))
        .with_for_update(skip_locked=True)
    ):
        lab.blob(row.storage_bucket, row.object_key, delete=True)
        row.object_key = None
        t = db.get(m.TaskRow, row.task_id)
        db.add(
            m.AuditRow(
                org_id=t.org_id,
                operation_id=uid(),
                actor_id="system",
                project_id=t.project_id,
                task_id=t.id,
                action="quarantine-purged",
                record=dict(artifact_id=row.id),
            )
        )
