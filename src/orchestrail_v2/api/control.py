"""Transaction boundary shared by the Wave 1 HTTP handlers and the local consumer."""

import json
import sqlite3
from datetime import UTC
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from orchestrail_v2.persistence import models as m

from .auth import (
    COOKIE,
    Key,
    assert_task_read_access,
    authenticate,
    digest,
    get_current_actor,
    lock_operation,
)
from .errors import fail, responses

WRITE = responses(401, 403, 404, 409, 422, 428)


def uid():
    return uuid4().hex


def fingerprint(data):
    return digest(json.dumps(data, sort_keys=True, separators=(",", ":")))


def as_utc(stamp):
    # SQLite drops timezone information. PostgreSQL uses the session timezone.
    return stamp.astimezone(UTC) if stamp.tzinfo else stamp.replace(tzinfo=UTC)


def expired(stamp):
    return stamp is not None and as_utc(stamp) <= m.utcnow()


def gate(db, org, exclusive=False):
    # Prevent a halt from racing past a transaction which has already checked it.
    if db.bind.dialect.name == "postgresql":
        fn = "pg_advisory_xact_lock" if exclusive else "pg_advisory_xact_lock_shared"
        db.execute(text(f"SELECT {fn}(1,hashtext(:org))"), {"org": org})


def halts(db, p):
    h = m.EmergencyHaltRow
    return db.scalars(
        select(h).where(
            h.active,
            (
                ((h.scope_type == "PROJECT") & (h.scope_id == p.id))
                | ((h.scope_type == "GLOBAL") & (h.scope_id == p.org_id))
            ),
        )
    ).all()


def check_halt(db, p):
    for h in halts(db, p):
        fail(
            422,
            "EMERGENCY_HALT_ACTIVE",
            scope_type=h.scope_type,
            scope_id=h.scope_id,
            actor_id=h.actor_id,
            reason=h.reason,
            updated_at=h.updated_at.isoformat(),
            missing_items=["emergency_halt"],
        )


def event(db, t, title, bump=True, notice=None):
    if bump:
        t.state_version += 1
    t.updated_at = m.utcnow()
    e = m.TaskTimelineEventRow
    seq = (db.scalar(select(func.max(e.task_sequence)).where(e.task_id == t.id)) or 0) + 1
    db.add(
        e(
            id=uid(),
            task_id=t.id,
            run_id=t.active_run_id or "",
            task_sequence=seq,
            tag="更新",
            title=title,
            notice=notice,
            detail="",
            occurred_at=t.updated_at.isoformat(),
        )
    )


def enqueue(db, t, kind, **payload):
    command = uid()
    db.add(
        m.OutboxRow(
            id=command,
            task_id=t.id,
            run_id=t.active_run_id,
            command_type=kind,
            command_key=f"{kind}:{command}",
            dispatch_status="PENDING",
            payload_json=dict(revision_id=t.current_revision_id, **payload),
        )
    )


def locked_roles(db, actor, project=None):
    role = m.ProjectRoleRow
    stmt = (
        select(role.role)
        .join(m.ProjectRow)
        .where(role.user_id == actor["id"], m.ProjectRow.org_id == actor["org_id"])
    )
    if project is not None:
        stmt = stmt.where(role.project_id == project)
    return set(db.scalars(stmt.with_for_update(read=True, of=role)))


def owner_access(db, actor, t):
    if not t or t.org_id != actor["org_id"]:
        fail(404)
    if t.owner_user_id != actor["id"]:
        fail(403)
    access = db.get(m.UserAccessRow, (actor["id"], t.id), with_for_update={"read": True})
    if not access or access.revoked or not access.can_read_material:
        fail(403, "PERMISSION_REVOKED")
    if "DEVELOPER" not in locked_roles(db, actor, t.project_id):
        fail(403, "ROLE_FORBIDDEN")


def state(t, expected):
    if expected != t.state_version:
        fail(
            409,
            "STALE_STATE_VERSION",
            expected_state_version=expected,
            current_state_version=t.state_version,
        )


def todo(d, body):
    if d.todo_version != body.expected_todo_version:
        fail(
            409,
            "STALE_TODO_VERSION",
            expected_todo_version=body.expected_todo_version,
            current_todo_version=d.todo_version,
        )
    if expired(d.expires_at):
        fail(409, "APPROVAL_BINDING_INVALIDATED")


class Write:
    task = project = decision = None

    def __init__(self, request, db, actor, key):
        self.db, self.actor, self.key, self.request = db, actor, key, request
        self.org = actor["org_id"]

    def authorize(self, action, task_id, project_id, decision_id):
        db = self.db
        if db.bind.dialect.name == "sqlite":
            try:
                db.execute(text("BEGIN IMMEDIATE"))
            except OperationalError as exc:
                # Only the initial execute can lose admission without a durable attempt.
                # Reauthorization after IN_FLIGHT must retain its original failure semantics.
                if (
                    action == "execute"
                    and self.task is None
                    and getattr(exc.orig, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY
                ):
                    fail(409, "ACTIVE_RUN_CONFLICT")
                raise
        gate(db, self.org, action == "halt")
        lock_operation(db, self.org, self.key)
        if decision_id:
            task_id = db.scalar(
                select(m.DecisionRow.task_id).where(
                    m.DecisionRow.id == decision_id, m.DecisionRow.org_id == self.org
                )
            )
            if not task_id:
                fail(404)
        if task_id:
            project_id = db.scalar(
                select(m.TaskRow.project_id).where(
                    m.TaskRow.id == task_id, m.TaskRow.org_id == self.org
                )
            )
            if not project_id:
                fail(404)
        if project_id:
            self.project = db.get(
                m.ProjectRow,
                project_id,
                with_for_update={"read": action not in ("policy", "submit", "resume", "create")},
            )
            if not self.project or self.project.org_id != self.org:
                fail(404)
        if (action in {"create", "submit", "resume", "reopen"}
                and self.project and self.project.readiness_status in
                {"PENDING_VERIFY", "DISABLED", "REVOKED"}):
            fail(422, "ADMISSION_BLOCKED", missing_items=["project_environment"])
        if task_id:
            self.task = db.get(m.TaskRow, task_id, with_for_update=True)
        if action == "refresh" and self.task.owner_user_id != self.actor["id"]:
            assert_task_read_access(db, self.actor, task_id)
        elif action in ("safe-stop", "verify-copy"):
            assigned = locked_roles(db, self.actor, project_id)
            if self.task.owner_user_id == self.actor["id"] or "DEVELOPER" in assigned:
                fail(
                    403,
                    "QUARANTINE_OWNER_FORBIDDEN" if action == "verify-copy" else "ROLE_FORBIDDEN",
                )
            if ("OPS" if action == "safe-stop" else "INDEPENDENT_SECURITY") not in assigned:
                fail(403, "ROLE_FORBIDDEN")
        elif action == "node-drain":
            if not {"OPS", "PLATFORM_ADMIN"}.intersection(locked_roles(db, self.actor)):
                fail(403, "ROLE_FORBIDDEN")
        elif action in ("halt", "budget"):
            if "PLATFORM_ADMIN" not in locked_roles(db, self.actor) and (
                not project_id or "PROJECT_MANAGER" not in locked_roles(db, self.actor, project_id)
            ):
                fail(403, "ROLE_FORBIDDEN")
        elif action in ("create", "policy"):
            required = "DEVELOPER" if action == "create" else "PROJECT_POLICY_ADMIN"
            if required not in locked_roles(db, self.actor, project_id):
                fail(403, "ROLE_FORBIDDEN")
        else:
            if action == "reopen" and (
                (self.project.admission or {}).get("read_allowed", True) is not True
                or self.task.owner_user_id != self.actor["id"]
                or "DEVELOPER" not in locked_roles(db, self.actor, project_id)
            ):
                fail(
                    403,
                    "REOPEN_PERMISSION_DENIED",
                    project_id=project_id,
                    reason="owner_or_project_role",
                )
            owner_access(db, self.actor, self.task)
        if scope := db.info.get("scope"):
            role = "INDEPENDENT_SECURITY" if action == "verify-copy" else "DEVELOPER"
            if not scope.allowed(db, self.actor, self.project, role):
                fail(403, "ROLE_FORBIDDEN")
        if decision_id:
            d = self.decision = db.get(m.DecisionRow, decision_id, with_for_update=True)
            if not d or d.task_id != task_id or d.owner_user_id != self.actor["id"]:
                fail(403)
            if expired(d.expires_at) and d.decision_type != "DELIVERY_CONFIRM_REAL":
                fail(409, "APPROVAL_BINDING_INVALIDATED")
        # Revalidate after waiting for locks (including replay).
        req = self.request
        sandbox = req.app.state.sandbox
        if (
            authenticate(
                db,
                req.cookies.get(COOKIE),
                req.headers.get("X-Actor-Id") if sandbox else None,
                sandbox=sandbox,
            )
            != self.actor
        ):
            fail(401)

    def run(
        self,
        action,
        body,
        effect,
        *,
        task_id=None,
        project_id=None,
        decision_id=None,
        status=200,
    ):
        self.authorize(action, task_id, project_id, decision_id)
        from ..ai.redaction import contains_credentials

        if contains_credentials([self.key, body.model_dump(mode="json")]):
            fail(422, missing_items=["sensitive_input"])
        db = self.db
        target = decision_id or task_id or project_id or self.org
        payload = fingerprint(
            [self.request.path_params, body.model_dump(mode="json", exclude_unset=True)]
        )
        op = db.get(m.OperationRow, (self.org, self.key))
        if op:
            if (op.actor_user_id, op.action, op.target_id, op.payload_hash) != (
                self.actor["id"],
                action,
                target,
                payload,
            ):
                fail(409, "IDEMPOTENCY_PAYLOAD_MISMATCH")
            if action == "create" and op.http_status == 201:
                owner_access(db, self.actor, db.get(m.TaskRow, op.response_json["task_id"]))
            if action in ("edit", "supplement") and op.http_status == 200:
                decision = db.get(m.DecisionRow, op.response_json["decision_id"])
                if (
                    not decision
                    or decision.owner_user_id != self.actor["id"]
                    or expired(decision.expires_at)
                ):
                    fail(409, "APPROVAL_BINDING_INVALIDATED")
            if action == "duplicates" and op.http_status == 200:
                for item in op.response_json:
                    assert_task_read_access(db, self.actor, item["task_id"])
            if (
                action == "preflight"
                and op.http_status < 300
                and op.response_json.get("delivery_mode") == "REAL"
            ):
                from .pilot import require_access
                from ..infra.gitlab import require_delivery

                keys = [row["repo_key"] for row in op.response_json["repositories"]]
                require_delivery(self, keys)
                require_access(self, keys)
            if action in ("execute", "reconcile") and op.http_status < 300:
                from .pilot import require_access

                require_access(
                    self,
                    db.get(m.DeliveryRow, op.response_json["delivery_id"]).context["plan"],
                )
            return JSONResponse(op.response_json, op.http_status)
        try:
            from contextlib import nullcontext

            with nullcontext() if action == "execute" else db.begin_nested():
                result = effect()
        except HTTPException as exc:
            if exc.status_code not in (409, 422, 428):
                raise
            status = exc.status_code
            result = {
                "error": dict(
                    exc.detail,
                    retryable=exc.detail.get("retryable", False),
                    operation_id=self.key,
                )
            }
        if isinstance(result, JSONResponse):
            status = result.status_code
            result = json.loads(result.body)
        db.add(
            m.OperationRow(
                org_id=self.org,
                operation_id=self.key,
                actor_user_id=self.actor["id"],
                action=action,
                target_id=target,
                payload_hash=payload,
                http_status=status,
                response_json=result,
            )
        )
        db.add(
            m.AuditRow(
                org_id=self.org,
                operation_id=self.key,
                actor_id=self.actor["id"],
                project_id=self.project.id if self.project else None,
                task_id=self.task.id if self.task else None,
                action=action,
                reason=(getattr(body, "reason", None) or getattr(body, "change_reason", None))
                if action in ("halt", "budget", "policy", "resolve", "submit", "supplement", "node-drain")
                else None,
                record=dict(
                    http_status=status,
                    node_id=self.request.path_params.get("node_id"),
                    payload_hash=payload,
                    real_remote_writes=getattr(self, "writes", 0),
                    business_code_writes=0,
                    repos=getattr(body, "repo_keys", None)
                    or getattr(getattr(body, "payload", None), "confirmed_repos", []),
                    parameters=body.model_dump(mode="json")
                    if action in ("halt", "budget", "policy", "node-drain")
                    else None,
                ),
            )
        )
        db.commit()
        broker = self.request.app.state.broker
        if not broker.pg:
            broker.publish()
        return JSONResponse(result, status)


def transaction(request: Request, key: Key, actor=Depends(get_current_actor)):
    with request.app.state.session_factory() as db:
        yield Write(request, db, actor, key)


Tx = Annotated[Write, Depends(transaction)]


def ensure_public(value, materials):
    """Treat every contiguous eight-character window as private, even without a prefix."""
    from ..ai.redaction import contains_credentials

    def overlong(item):
        if isinstance(item, dict):
            return any(overlong(k) or overlong(v) for k, v in item.items())
        if isinstance(item, list):
            return any(overlong(v) for v in item)
        # Bound unstructured runs before the shared credential recognizer.
        return isinstance(item, str) and any(len(line) > 4096 for line in item.splitlines())

    if overlong(value) or contains_credentials(value):
        fail(422, missing_items=["sensitive_input"])
    windows = {s[i:i + 8] for s in materials for i in range(len(s) - 7)}

    def overlaps(item):
        if isinstance(item, dict):
            return any(overlaps(k) or overlaps(v) for k, v in item.items())
        if isinstance(item, list):
            return any(overlaps(v) for v in item)
        if isinstance(item, (str, int)):
            string = str(item)
            return any(string[i:i + 8] in windows for i in range(len(string) - 7))
        return False

    if windows and overlaps(value):
        fail(422, missing_items=["sensitive_input"])


def check_admin(db, actor, request):
    sandbox = request.app.state.sandbox
    current = authenticate(
        db, request.cookies.get(COOKIE),
        request.headers.get("X-Actor-Id") if sandbox else None, sandbox=sandbox,
    )
    if current != actor or "PLATFORM_ADMIN" not in locked_roles(db, actor):
        fail(403, "ROLE_FORBIDDEN")


def reserve_probe(factory, actor):
    """Reserve before sending any GET, including attempts that fail or time out."""
    from datetime import timedelta
    from math import ceil

    with factory.begin() as db:
        if db.bind.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        else:
            db.execute(text("SELECT pg_advisory_xact_lock(3,hashtext(:actor))"),
                       dict(actor=actor["id"]))
        now = m.utcnow()
        audit = m.AuditRow
        recent = db.scalars(select(audit.created_at).filter_by(
            org_id=actor["org_id"], actor_id=actor["id"], action="admin-probe-attempt"
        ).where(audit.created_at > now - timedelta(minutes=1))
            .order_by(audit.created_at.desc()).limit(10)).all()
        if len(recent) >= 10:
            delay = 60 - (now - as_utc(recent[-1])).total_seconds()
            fail(429, "ADMIN_PROBE_RATE_LIMITED", retryable=True, retry_after_seconds=max(1, ceil(delay)))
        db.add(audit(org_id=actor["org_id"], operation_id=uid(), actor_id=actor["id"],
                     action="admin-probe-attempt", record={"real_remote_writes": 0}))


def eligible_members(db, org, *, lock=False):
    from ..infra.gitlab_transition import named_actor

    allowed = {"DEVELOPER", "INDEPENDENT_SECURITY"}
    stmt = select(m.UserRow).filter_by(org_id=org).order_by(m.UserRow.id)
    result = {}
    for person in db.scalars(stmt.with_for_update() if lock else stmt):
        if not (named_actor(person.id) and person.oidc_issuer and named_actor(person.oidc_subject)):
            continue
        bound = db.execute(select(m.ProjectRoleRow.role, m.ProjectRow.org_id).join(m.ProjectRow)
                           .where(m.ProjectRoleRow.user_id == person.id)).all()
        if any(tenant != org for _, tenant in bound):
            continue
        assigned = {role for role, _ in bound}
        available = assigned or allowed
        if available <= allowed and len(assigned) <= 1:
            result[person.id] = dict(actor_id=person.id, name=person.name, dept=person.dept,
                                     eligible_roles=sorted(available))
    return result


def sync_members(db, row, members):
    from sqlalchemy import delete, update

    role = m.ProjectRoleRow
    desired = {(v["actor_id"], v["project_role"]) for v in members}
    directory = eligible_members(db, row.org_id, lock=True) if members else {}
    for actor, kind in desired:
        if actor not in directory or kind not in directory[actor]["eligible_roles"]:
            fail(422, missing_items=["member_bindings"])
    db.flush()
    current = set(db.execute(select(role.user_id, role.role).filter_by(project_id=row.id)))
    if not members:
        tasks = select(m.TaskRow.id).filter_by(project_id=row.id, org_id=row.org_id)
        db.execute(update(m.UserAccessRow).where(m.UserAccessRow.task_id.in_(tasks)).values(
            revoked=True, can_read_material=False, revoke_reason="PROJECT_WITHDRAWN",
        ))
    for actor, kind in current - desired:
        if not members or kind in {"DEVELOPER", "INDEPENDENT_SECURITY"}:
            db.execute(delete(role).filter_by(project_id=row.id, user_id=actor, role=kind))
    for actor, kind in desired - current:
        db.add(role(project_id=row.id, user_id=actor, role=kind))


def project_receipt(db, actor, key, action, project, payload, params, result, status):
    db.add(m.OperationRow(
        org_id=actor["org_id"], operation_id=key, actor_user_id=actor["id"], action=action,
        target_id=project, payload_hash=payload, http_status=status, response_json=result,
    ))
    params = {name: value for name, value in params.items()
              if name not in {"ca_bundle_pem", "draft_connection"}}
    db.add(m.AuditRow(
        org_id=actor["org_id"], operation_id=key, actor_id=actor["id"], action=action,
        project_id=project if project != "_draft" else None,
        reason=params.get("reason") or params.get("change_reason"),
        record=dict(parameters=params, payload_hash=payload, http_status=status,
                    business_code_writes=0, real_remote_writes=0),
    ))
