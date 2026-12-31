"""Project governance. Write-only material never crosses the generic Write boundary."""

import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select

from ..delivery.builtin_gitlab import TransportViolation, deadline, validate_web_origin
from ..diagnostics import PrivateDict
from ..domain.models import ACTIVE_RUN_STATUSES
from ..infra import gitlab_transition as binding
from ..infra.gitlab import GenericGitLabAdapter, ProjectGitLab, require
from ..node import registry as nodes
from ..persistence import models as m
from ..runner.profile import profile
from ..workspace import registry
from . import control, project_onboarding_schemas as s
from .auth import Key, get_current_actor, lock_operation, roles
from .errors import fail, responses

READ = {"AUDITOR", "PROJECT_MANAGER", "OPS"}
ADMIN = "PLATFORM_ADMIN"
router = APIRouter(prefix="/v2/admin/projects", responses=responses(401, 403, 404, 422, 503, onboarding=True))
WRITE = responses(409, onboarding=True)
PROBE = responses(409, 429, onboarding=True)
Actor = Annotated[dict, Depends(get_current_actor)]


def lookup(db, actor, project, *, lock=False):
    if (store := db.info.get("onboarding_roles")) and project == store.anchor:
        fail(404)
    row = db.get(m.ProjectRow, project, with_for_update=lock, populate_existing=lock)
    if not row or row.org_id != actor["org_id"]:
        fail(404)
    return row


def installed(request):
    pilot = request.app.state.pilot
    return pilot.configs if isinstance(pilot, ProjectGitLab) else PrivateDict()


@router.get("", response_model_exclude_unset=True)
def admin_projects(request: Request, actor: Actor) -> s.AdminProjects:
    with request.app.state.session_factory() as db:
        assigned = set(roles(db, actor))
        manage = ADMIN in assigned
        stmt = select(m.ProjectRow).filter_by(org_id=actor["org_id"]).order_by(m.ProjectRow.id)
        if store := db.info.get("onboarding_roles"):
            stmt = stmt.where(m.ProjectRow.id != store.anchor)
        extra = {}
        if manage:
            try:
                allowed = registry.intranet_origins()
            except ValueError:
                fail(503, "CREDENTIAL_VAULT_UNAVAILABLE", reason="CONFIGURATION")
            extra.update(available_members=list(control.eligible_members(db, actor["org_id"]).values()),
                         allowed_intranet_http_origins=allowed)
        elif assigned & READ:
            grants = select(m.ProjectRoleRow.project_id).filter_by(user_id=actor["id"]).where(
                m.ProjectRoleRow.role.in_(READ))
            stmt = stmt.where(m.ProjectRow.id.in_(grants))
        else:
            fail(403, "ROLE_FORBIDDEN")
        configs = installed(request)
        return dict(actor=actor, can_manage=manage, **extra,
                    available_nodes=nodes.items(db, actor["org_id"]) if manage else [],
                    items=[s.summary(row, configs.get(row.id)) for row in db.scalars(stmt)])


@router.get("/{project_id}")
def admin_project(project_id: str, request: Request, actor: Actor) -> s.AdminProjectDetail:
    with request.app.state.session_factory() as db:
        manage = ADMIN in roles(db, actor)
        if not manage and not READ.intersection(roles(db, actor, project_id)):
            fail(403, "ROLE_FORBIDDEN")
        row = lookup(db, actor, project_id)
        return s.detail(row, installed(request).get(row.id), manage)


def version(row, expected):
    if row.config_version != expected:
        fail(409, "STALE_PROJECT_CONFIG_VERSION", retryable=True, project_id=row.id,
             expected_config_version=expected, current_config_version=row.config_version)


def sync_members(db, row, members):
    store = db.info.get("onboarding_roles")
    (store.sync if store else control.sync_members)(db, row, members)


def lifecycle(db, row, body, meta):
    if body.action == "ENABLE_SIMULATION":
        if not (meta.get("last_verify_status") == "PASS"
                and meta.get("last_verify_config_version") == row.config_version
                and timedelta(0) <= m.utcnow() - datetime.fromisoformat(meta["last_verify_at"])
                <= timedelta(hours=24)):
            fail(422, "PROJECT_VERIFY_REQUIRED", project_id=row.id,
                 config_version=row.config_version,
                 last_verify_status=meta.get("last_verify_status", "UNVERIFIED"))
        row.readiness_status = "READY"
        meta["onboarding_status"] = "ACTIVE_SIMULATION"
    elif body.action == "DISABLE":
        row.readiness_status = meta["onboarding_status"] = "DISABLED"
    else:
        if body.confirm_project_id != row.id:
            fail(422, missing_items=["confirm_project_id"])
        count = db.scalar(select(func.count()).select_from(m.TaskRunRow).join(
            m.TaskRow, m.TaskRunRow.task_id == m.TaskRow.id
        ).where(m.TaskRow.project_id == row.id, m.TaskRunRow.status.in_(ACTIVE_RUN_STATUSES)))
        if count:
            fail(409, "PROJECT_HAS_ACTIVE_RUNS", project_id=row.id, active_runs=count)
        sync_members(db, row, [])
        row.readiness_status = meta["onboarding_status"] = "REVOKED"
        meta["member_bindings"] = []
        meta["ca_bundle_configured"] = False
        row.admission = dict(row.admission, read_allowed=False, write={}, deliver={}, accept={})


def inspect(adapter, body):
    require(body.repo_key in adapter.projects)
    registry.branch(body.target_branch)
    try:
        result = adapter.inspect_remote(body.repo_key, body.target_branch, body.file_paths)
        return s.Inspection.model_validate(result).model_dump(mode="json")
    except TransportViolation:
        raise
    except Exception:
        fail(422, missing_items=["remote_inspection"])


def verify(adapter, row, body):
    keys = list(adapter.projects) if body.repo_keys is None else body.repo_keys
    require(len(keys) == len(set(keys)) and set(keys) <= adapter.projects.keys())
    steps = profile(row).steps
    start = time.monotonic()
    checks = [adapter.diagnose(key, steps) for key in keys]
    complete = len(keys) == len(adapter.projects)
    ok = all(c["status"] == "PASS" for c in checks)
    state = row.onboarding["onboarding_status"]
    if state == "DRAFT" and ok and complete:
        state = "VERIFIED"
    return s.Step1VerifyReport(
        verify_id="vrf-" + control.uid(), project_id=row.id, config_version=row.config_version,
        overall_status="PASS" if ok else "FAIL", onboarding_status=state,
        verified_at=m.utcnow().isoformat(), duration_ms=int(1000 * (time.monotonic() - start)),
        remote_writes=0, can_enable_simulation=ok and complete, repositories=checks,
    ).model_dump(mode="json")


class CredentialSafeTx:
    def __init__(self, request, actor, key):
        self.request, self.actor, self.key = request, actor, key
        self.factory = request.app.state.session_factory
        self.org = actor["org_id"]
        self.pilot = request.app.state.pilot
        self.vault = request.app.state.vault
        self.pairs = PrivateDict()

    def run(self, action, project, body):
        self.target, self.action = project, "onboard-" + action
        self.status = 201 if action == "create" else 200
        try:
            if project.casefold() == "mall-core":
                fail(403, "PROTECTED_PROJECT_IMMUTABLE", project_id="mall-core")
            if action == "draft":
                self.pairs[body.repo_key] = body.draft_connection.take()
            if action in ("create", "rotate"):
                for repo in body.repos if action == "create" else body.rotations:
                    require(repo.repo_key not in self.pairs)
                    self.pairs[repo.repo_key] = repo.take()
            if action in ("create", "draft"):
                source = body if action == "create" else body.draft_connection
                validate_web_origin(source.origin, source.transport_policy,
                                    source.confirm_intranet_http_risk, source.ca_bundle_pem)
            include = body.model_fields_set if isinstance(body, s.EditProject) else None
            self.params = body.model_dump(mode="json", include=include)
            self.check_public([self.key, project, self.params], installed(self.request))
            if (len(self.request.headers.getlist("idempotency-key")) != 1
                    or self.key in self.request.cookies.values()):
                fail(422, missing_items=["Idempotency-Key"])
            try:
                registry.identifier(body.repo_key if action == "draft" else project)
            except ValueError:
                fail(422, missing_items=["repo_key" if action == "draft" else "project_id"])
            self.payload = control.fingerprint(self.params)
            with self.factory() as db:
                if action in ("verify", "inspect", "draft"):
                    return self.probe(db, action, body)
                if self.vault is None or not isinstance(self.pilot, ProjectGitLab):
                    fail(503, "CREDENTIAL_VAULT_UNAVAILABLE", reason="CONFIGURATION")
                with self.vault.locked(db) as configs:
                    self.check_public([self.key, project, self.params], configs)
                    if old := self.replay(db):
                        return old
                    try:
                        row, candidate = self.apply(db, configs, action, body)
                        result = s.detail(row, candidate, True, self.key)
                        self.record(db, result, configs)
                    except (KeyError, ValueError, TypeError, AttributeError):
                        fail(422, missing_items=["project_configuration"])
                    self.vault.commit(db, row, candidate, self.pilot, db.info.get("scope"))
                    return result
        except TransportViolation:
            fail(422, "INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED", policy_reason="TRANSPORT")
        except HTTPException:
            raise
        except ValueError as exc:
            if exc.args in (("invalid identifier",), ("unverified GitLab policy",)):
                fail(422, missing_items=["project_configuration"])
            fail(503, "CREDENTIAL_VAULT_UNAVAILABLE", reason="INSTALLATION")
        except Exception:
            fail(503, "CREDENTIAL_VAULT_UNAVAILABLE", reason="TRANSACTION")
        finally:
            self.pairs.clear()

    def check_public(self, fields, configs):
        values = [v for pair in self.pairs.values() for v in pair.values()]
        values.extend(binding.managed_values(configs))
        control.ensure_public(fields, values)

    def replay(self, db):
        lock_operation(db, self.org, self.key)
        control.check_admin(db, self.actor, self.request)
        op = db.get(m.OperationRow, (self.org, self.key))
        if op:
            if (op.actor_user_id, op.action, op.target_id, op.payload_hash) != (
                    self.actor["id"], self.action, self.target, self.payload):
                fail(409, "IDEMPOTENCY_PAYLOAD_MISMATCH")
            self.check_public(op.response_json, installed(self.request))
            return op.response_json

    def record(self, db, result, configs):
        self.check_public(result, configs)
        control.project_receipt(db, self.actor, self.key, self.action, self.target,
                                self.payload, self.params, result, self.status)

    def apply(self, db, configs, action, body):
        now = m.utcnow().isoformat()
        if action == "create":
            if (self.target.casefold() in {k.casefold() for k in configs}
                    or db.scalar(select(m.ProjectRow.id).where(
                        func.lower(m.ProjectRow.id) == self.target.lower()))):
                fail(409, "PROJECT_ID_ALREADY_EXISTS", project_id=self.target, conflict_kind="ID")
            row = m.ProjectRow(id=self.target, org_id=self.org, onboarding={},
                               policy_updated_at=m.utcnow(), policy_updated_by=self.actor["id"])
        else:
            row = lookup(db, self.actor, self.target, lock=True)
            version(row, body.expected_config_version)
            if row.readiness_status == "REVOKED":
                fail(422, missing_items=["active_project"])
            if row.id not in configs:
                fail(503, "CREDENTIAL_VAULT_UNAVAILABLE", reason="MISSING_PROJECT")
            if not row.onboarding:
                self.adopt(row, configs[row.id])
        old = row.onboarding
        if action == "lifecycle":
            if body.action == "ENABLE_SIMULATION":
                source = configs[row.id]
                validate_web_origin(source["origin"], source.get("transport_policy", registry.HTTPS), True)
            meta = dict(old)
            lifecycle(db, row, body, meta)
            candidate = None if row.readiness_status == "REVOKED" else configs[row.id]
            if candidate and candidate.get("ca_bundle"):
                candidate["ca_bundle_pem"] = binding._read_private(
                    Path(candidate["ca_bundle"]), 32768)
        else:
            rotations = {r["repo_key"]: r for r in self.params.get("rotations", [])}
            candidate = binding.configure_project(row, configs, self.params, self.pairs, rotations, now)
            meta = dict(row.onboarding)
            if action != "edit" or binding.verification_changed(
                configs[row.id], candidate, old, meta
            ):
                meta.update(last_verify_status="UNVERIFIED", last_verify_at=None,
                            last_verify_config_version=None, last_step1_report=None)
                if row.readiness_status != "DISABLED":
                    row.readiness_status = "PENDING_VERIFY"
                    meta["onboarding_status"] = "DRAFT"
            if action == "create":
                db.add(row)
            sync_members(db, row, meta["member_bindings"])
        number = 1 if action == "create" else row.config_version + 1
        if meta.get("last_verify_config_version") == row.config_version:
            meta["last_verify_config_version"] = number
        row.onboarding = dict(meta, config_version=number, updated_at=now,
                              updated_by=self.actor["id"])
        return row, candidate

    @staticmethod
    def adopt(row, config):
        require(not config.get("real_delivery_allowed") and not row.admission.get("real_delivery_allowed"))
        view = s.detail(row, config, True)
        row.onboarding = dict(config_version=1, member_bindings=view["member_bindings"],
                              onboarding_status=view["onboarding_status"])

    def probe(self, db, action, body):
        if old := self.replay(db):
            return old
        control.reserve_probe(self.factory, self.actor)
        marker = deadline.set(time.monotonic() + 60)
        try:
            if action == "draft":
                connection = body.draft_connection
                registry.branch(body.target_branch)
                pair = self.pairs[body.repo_key]
                if pair["delivery"] == pair["observer"]:
                    binding.reject_reuse("_draft", "BOT_BINDING")
                adapter = GenericGitLabAdapter.for_draft(
                    body.repo_key, body.target_branch, connection, pair)
                try:
                    result = inspect(adapter, body)
                    self.record(db, result, installed(self.request))
                finally:
                    adapter.http.close()
                    adapter._pairs.clear()
                    pair.clear()
            else:
                row = lookup(db, self.actor, self.target)
                number = row.config_version
                if row.readiness_status == "REVOKED":
                    fail(422, missing_items=["active_project"])
                if not isinstance(self.pilot, ProjectGitLab) or row.id not in self.pilot.adapters:
                    fail(503, "CREDENTIAL_VAULT_UNAVAILABLE", reason="MISSING_PROJECT")
                with self.pilot.lease(row.id) as adapter:
                    self.pairs.update(adapter._pairs)
                    require(adapter.matches(row))
                    validate_web_origin(adapter.base, adapter.policy, True)
                    if not row.onboarding:
                        self.adopt(row, self.pilot.configs[row.id])
                    result = verify(adapter, row, body) if action == "verify" else inspect(adapter, body)
                    self.record(db, result, self.pilot.configs)
                if action == "verify":
                    row = lookup(db, self.actor, self.target, lock=True)
                    version(row, number)
                    ok = result["can_enable_simulation"]
                    state = "PASS" if ok else "FAIL" if result["overall_status"] == "FAIL" else "UNVERIFIED"
                    row.onboarding = dict(row.onboarding, onboarding_status=result["onboarding_status"],
                        last_verify_status=state, last_verify_config_version=number,
                        last_step1_report=result, last_verify_at=result["verified_at"],
                        updated_by=self.actor["id"], updated_at=result["verified_at"])
            db.commit()
            return result
        finally:
            deadline.reset(marker)


def manager(request: Request, actor: Actor):
    with request.app.state.session_factory() as db:
        if ADMIN not in roles(db, actor):
            fail(403, "ROLE_FORBIDDEN")
        if request.path_params.get("project_id", "").casefold() == "mall-core":
            fail(403, "PROTECTED_PROJECT_IMMUTABLE", project_id="mall-core")
    return actor


def transaction(request: Request, key: Key, actor=Depends(manager)):
    return CredentialSafeTx(request, actor, key)


Tx = Annotated[CredentialSafeTx, Depends(transaction)]


@router.post("", status_code=201, responses=WRITE)
def create_project(body: s.CreateProject, tx: Tx) -> s.AdminProjectDetail:
    return tx.run("create", body.project_id, body)


@router.patch("/{project_id}", responses=WRITE)
def edit_project(project_id: str, body: s.EditProject, tx: Tx) -> s.AdminProjectDetail:
    return tx.run("edit", project_id, body)


@router.post("/{project_id}/credentials/rotate", responses=WRITE)
def rotate_project(project_id: str, body: s.RotateBots, tx: Tx) -> s.AdminProjectDetail:
    return tx.run("rotate", project_id, body)


@router.post("/{project_id}/verify", responses=PROBE)
def verify_project(project_id: str, body: s.VerifyProject, tx: Tx) -> s.Step1VerifyReport:
    return tx.run("verify", project_id, body)


@router.post("/_draft/remote-inspect", responses=PROBE)
def inspect_draft(body: s.InspectDraft, tx: Tx) -> s.Inspection:
    return tx.run("draft", "_draft", body)


@router.post("/{project_id}/remote-inspect", responses=PROBE)
def inspect_project(project_id: str, body: s.InspectProject, tx: Tx) -> s.Inspection:
    return tx.run("inspect", project_id, body)


@router.post("/{project_id}/lifecycle", responses=WRITE)
def change_lifecycle(project_id: str, body: s.Lifecycle, tx: Tx) -> s.AdminProjectDetail:
    return tx.run("lifecycle", project_id, body)
