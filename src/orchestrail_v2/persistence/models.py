"""RFC §2 核心数据库模型定义（Task / TaskRevision / TaskRun / Decision / Artifact / Delivery）。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from .execution import Binding, Dispatch, Registry
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class ProjectRow(Base):
    __tablename__ = "projects"
    # Offline installs may still run 0007/0008. Only the onboarding service
    # reads or sets this column, including on INSERT RETURNING.
    __mapper_args__ = {"eager_defaults": False}
    onboarding = mapped_column(
        JSON(none_as_null=True), nullable=True, deferred=True, server_default=FetchedValue()
    )

    @property
    def config_version(self):
        return (self.onboarding or {}).get("config_version", 1)

    admission = mapped_column(JSON, nullable=True)
    policy_updated_by: Mapped[str | None] = mapped_column(String(128))
    policy_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness_status: Mapped[str] = mapped_column(String(32), nullable=False, default="READY")
    repos_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    checks_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    @property
    def repositories(self):
        from ..workspace.registry import registry

        return registry(self)

    def register_repositories(self, rows):
        """For the control-plane loader only. Keep legacy alias keys on disk."""
        import json
        from ..workspace.registry import real
        from ..api.errors import fail

        old = self.repos_json
        try:
            self.repos_json = json.dumps(rows)
            checked = self.repositories
            if not any(r.modifiable for r in checked.values()):
                fail(422, missing_items=["project_repositories"])
            self.repos_json = json.dumps([r.legacy() for r in checked.values()], ensure_ascii=False)
            if real(self):
                self.admission = dict(self.admission or {}, real_delivery_allowed=False)
        except Exception:
            self.repos_json = old
            raise


class TaskRow(Binding, Base):
    __tablename__ = "tasks"
    next_draft = mapped_column(JSON, nullable=True)
    review_required = mapped_column(Boolean, nullable=True)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_name: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    external_source: Mapped[str] = mapped_column(String(256), nullable=False)
    current_revision_id: Mapped[str] = mapped_column(String(64), nullable=False)
    active_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    stage_label: Mapped[str] = mapped_column(String(64), nullable=False)
    closure_state: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class TaskRevisionRow(Binding, Base):
    __tablename__ = "task_revisions"
    workflow_release_id = mapped_column(String(64), nullable=True)
    delivery_mode = mapped_column(String(16), nullable=True)
    parent_revision_id: Mapped[str | None] = mapped_column(ForeignKey("task_revisions.id"))
    source_refs_json: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("task_id", "id"),
        CheckConstraint(
            "fix_rounds_used >= 0 AND fix_rounds_limit = 3 AND fix_rounds_used <= fix_rounds_limit",
            name="ck_fix_rounds_bound",
        ),
        UniqueConstraint("task_id", "revision_no", name="uq_task_revision_no"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False, index=True)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    pinned_policy_release_id: Mapped[str] = mapped_column(String(64), nullable=False)
    fix_rounds_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fix_rounds_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    acceptance_criteria_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")


class TaskRunRow(Dispatch, Base):
    __tablename__ = "task_runs"
    workspace_snapshot = mapped_column(JSON, nullable=True)
    approved_plan_id = mapped_column(String(64), nullable=True)
    testing_started_at = mapped_column(DateTime(timezone=True), nullable=True)
    workflow_exec_id: Mapped[str | None] = mapped_column(String(128))
    safe_stop_evidence_ref: Mapped[str | None] = mapped_column(String(128))
    last_event_seq: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        UniqueConstraint("revision_id", "id"),
        ForeignKeyConstraint(
            ["task_id", "revision_id"], ["task_revisions.task_id", "task_revisions.id"]
        ),
        CheckConstraint("attempt_fence_token > 0"),
        Index(
            "uq_active_run_per_task",
            "task_id",
            unique=True,
            sqlite_where=text(
                "status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"
            ),
            postgresql_where=text(
                "status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"
            ),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    run_no: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt_fence_token: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class DecisionRow(Base):
    __tablename__ = "decisions"
    resolution = mapped_column(JSON, nullable=True)
    org_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    target_ref: Mapped[str | None] = mapped_column(String(128))

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id"), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    decision_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    todo_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    binding_hash: Mapped[str] = mapped_column(String(128), nullable=False, default="")


class ArtifactRow(Base):
    round_no = mapped_column(Integer)
    ac_id = mapped_column(String(64))
    __tablename__ = "artifacts"
    org_id: Mapped[str] = mapped_column(String(64))
    __table_args__ = (CheckConstraint("sanitization_status IN ('CLEAN','QUARANTINED','REPLACED')"),)
    step_id: Mapped[str | None] = mapped_column(String(128))
    storage_bucket: Mapped[str | None] = mapped_column(String(128))
    object_key: Mapped[str | None] = mapped_column(String(128))
    sha256: Mapped[str | None] = mapped_column(String(128))
    user_access_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    audit_retain_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    tested_commits_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    sanitization_status: Mapped[str] = mapped_column(String(32), nullable=False, default="CLEAN")
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_missing_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class DeliveryRepoRow(Base):
    __tablename__ = "delivery_repositories"
    __table_args__ = (
        UniqueConstraint("delivery_id", "repo_key"),
        ForeignKeyConstraint(["delivery_id", "mode"], ["deliveries.id", "deliveries.mode"]),
        CheckConstraint("action_kind IN ('CREATE_MR','UPDATE_MR','PLANNED_NOOP')"),
    )
    target_head: Mapped[str | None] = mapped_column(String(128))
    previous_mr_ref: Mapped[str | None] = mapped_column(String(128))
    verified_mr_ref: Mapped[str | None] = mapped_column(String(128))

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    delivery_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="REAL")
    repo_key: Mapped[str] = mapped_column(String(64), nullable=False)
    action_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    tested_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    target_branch: Mapped[str] = mapped_column(String(240), nullable=False)
    mr_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mr_url: Mapped[str | None] = mapped_column(String(256), nullable=True)
    repo_status: Mapped[str] = mapped_column(String(32), nullable=False)
    merge_state: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")
    summary: Mapped[str] = mapped_column(Text, nullable=False)


class TaskTimelineEventRow(Base):
    notice: Mapped[dict | None] = mapped_column(JSON)
    __tablename__ = "task_timeline_events"
    __table_args__ = (UniqueConstraint("task_id", "task_sequence", name="uq_task_seq"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    tag: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[str] = mapped_column(String(32), nullable=False)


class UserAccessRow(Base):
    """独立于项目角色的任务材料读取授权。"""

    __tablename__ = "user_access"
    __table_args__ = (
        ForeignKeyConstraint(["user_id"], ["users.id"]),
        ForeignKeyConstraint(["task_id"], ["tasks.id"]),
    )

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    can_read_material: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    revoke_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)


class UserRow(Base):
    __tablename__ = "users"
    oidc_issuer: Mapped[str | None] = mapped_column(String(256))
    oidc_subject: Mapped[str | None] = mapped_column(String(256))
    __table_args__ = (UniqueConstraint("oidc_issuer", "oidc_subject"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    email: Mapped[str] = mapped_column(String(128))
    dept: Mapped[str] = mapped_column(String(128))
    org_id: Mapped[str] = mapped_column(String(128))


class ProjectRoleRow(Base):
    __tablename__ = "project_roles"
    __table_args__ = (
        ForeignKeyConstraint(["user_id"], ["users.id"]),
        ForeignKeyConstraint(["project_id"], ["projects.id"]),
    )
    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role: Mapped[str] = mapped_column(String(64), primary_key=True)


class SessionRow(Base):
    __tablename__ = "sessions"
    sandbox: Mapped[bool] = mapped_column(Boolean, default=False)
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlanVersionRow(Base):
    __tablename__ = "plan_versions"
    snapshot = mapped_column(JSON, nullable=True)
    __table_args__ = (
        UniqueConstraint("run_id", "plan_no"),
        CheckConstraint("plan_no > 0"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id"))
    plan_no: Mapped[int] = mapped_column(Integer)
    plan_artifact_ref: Mapped[str] = mapped_column(String(128))
    testcase_artifact_ref: Mapped[str] = mapped_column(String(128))
    repo_scope_json: Mapped[dict] = mapped_column(JSON)
    repo_baselines_json: Mapped[dict] = mapped_column(JSON)
    content_hash: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(128))


class OperationRow(Base):
    __tablename__ = "idempotency_operations"
    __table_args__ = (CheckConstraint("http_status BETWEEN 100 AND 599"),)
    org_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    operation_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    actor_user_id: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(128))
    target_id: Mapped[str] = mapped_column(String(128))
    payload_hash: Mapped[str] = mapped_column(String(128))
    http_status: Mapped[int] = mapped_column(Integer)
    response_json: Mapped[dict] = mapped_column(JSON)


class OutboxRow(Base):
    consumed_at = mapped_column(DateTime(timezone=True), nullable=True)
    __tablename__ = "outbox_commands"
    __table_args__ = (UniqueConstraint("command_key"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id"))
    command_type: Mapped[str] = mapped_column(String(128))
    command_key: Mapped[str] = mapped_column(String(128))
    payload_json: Mapped[dict] = mapped_column(JSON)
    dispatch_status: Mapped[str] = mapped_column(String(128))
    ack_receipt_json: Mapped[dict | None] = mapped_column(JSON)


class RepoWriteGrantRow(Base):
    __tablename__ = "repo_write_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["task_id", "revision_id"], ["task_revisions.task_id", "task_revisions.id"]
        ),
        CheckConstraint("expires_at > granted_at"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"))
    repo_key: Mapped[str] = mapped_column(String(128))
    grant_scope: Mapped[str] = mapped_column(String(128))
    source_ref: Mapped[str] = mapped_column(String(128))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FixRoundRow(Base):
    __tablename__ = "fix_round_ledger"
    __table_args__ = (
        UniqueConstraint("revision_id", "round_no"),
        CheckConstraint("round_no BETWEEN 1 AND 3"),
        ForeignKeyConstraint(["revision_id", "run_id"], ["task_runs.revision_id", "task_runs.id"]),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id"))
    round_no: Mapped[int] = mapped_column(Integer)
    trigger_source: Mapped[str] = mapped_column(String(128))
    first_write_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    repos_touched_json: Mapped[dict] = mapped_column(JSON)
    outcome: Mapped[str | None] = mapped_column(String(128))


class TestServiceLeaseRow(Base):
    __tablename__ = "test_service_leases"
    workspace_metadata = mapped_column(JSON, nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["task_id", "revision_id"], ["task_revisions.task_id", "task_revisions.id"]
        ),
        ForeignKeyConstraint(["revision_id", "run_id"], ["task_runs.revision_id", "task_runs.id"]),
        UniqueConstraint("endpoint_token_hash"),
        CheckConstraint(
            "(ready_at IS NULL AND expires_at IS NULL) OR (ready_at IS NOT NULL AND expires_at IS NOT NULL AND expires_at > ready_at)"
        ),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id"))
    tested_commits_hash: Mapped[str] = mapped_column(String(128))
    node_id: Mapped[str] = mapped_column(String(128))
    endpoint_token_hash: Mapped[str] = mapped_column(String(128))
    snapshot_manifest_ref: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(128))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PilotRecord(Base):
    __tablename__ = "pilot_records"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    kind: Mapped[str] = mapped_column(String(48))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    data: Mapped[dict] = mapped_column(JSON)


class DeliveryRow(Base):
    status: Mapped[str | None] = mapped_column(String(48))
    context: Mapped[dict | None] = mapped_column(JSON)
    real_remote_writes = mapped_column(Integer, nullable=False, server_default="0")
    can_enter_acceptance = mapped_column(Boolean, nullable=False, server_default=text("false"))
    __tablename__ = "deliveries"
    __table_args__ = (
        UniqueConstraint("id", "mode"),
        CheckConstraint(
            "mode='REAL' OR (mode='SIMULATION' AND real_remote_writes=0 AND NOT can_enter_acceptance)",
            name="ck_delivery_mode_guard",
        ),
        CheckConstraint("mode IN ('SIMULATION','REAL')"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id"))
    decision_id: Mapped[str] = mapped_column(ForeignKey("decisions.id"))
    mode: Mapped[str] = mapped_column(String(128))
    binding_hash: Mapped[str] = mapped_column(String(128))


class DeliveryAttemptRow(Base):
    __tablename__ = "delivery_attempts"
    __table_args__ = (UniqueConstraint("delivery_repo_id", "effect_type", "effect_key"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    delivery_repo_id: Mapped[str] = mapped_column(ForeignKey("delivery_repositories.id"))
    effect_type: Mapped[str] = mapped_column(String(128))
    effect_key: Mapped[str] = mapped_column(String(512))
    attempt_status: Mapped[str] = mapped_column(String(128))
    remote_ref: Mapped[str | None] = mapped_column(String(128))


class DeliveryObservationRow(Base):
    __tablename__ = "delivery_observations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("delivery_attempts.id"))
    remote_ref: Mapped[str] = mapped_column(String(128))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    merge_state: Mapped[str] = mapped_column(String(128))


class PolicyPackRow(Base):
    __tablename__ = "policy_packs"
    __table_args__ = (
        UniqueConstraint("project_id", "version"),
        CheckConstraint("version > 0"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    version: Mapped[int] = mapped_column(Integer)
    optional_checks_json: Mapped[dict] = mapped_column(JSON)
    change_reason: Mapped[str] = mapped_column(String(128))
    updated_by: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmergencyHaltRow(Base):
    __tablename__ = "emergency_halts"
    __table_args__ = (
        UniqueConstraint("scope_type", "scope_id"),
        CheckConstraint("scope_type IN ('PROJECT','GLOBAL')"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_type: Mapped[str] = mapped_column(String(128))
    scope_id: Mapped[str] = mapped_column(String(128))
    active: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(String(128))
    actor_id: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BudgetOverrideRow(Base):
    __tablename__ = "budget_overrides"
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), primary_key=True)
    amount = mapped_column(Numeric(16, 2), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actor_id: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)


class AuditRow(Base):
    __tablename__ = "control_audit"
    org_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    operation_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64))
    project_id: Mapped[str | None] = mapped_column(String(64))
    task_id: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    record: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Execution(Base):
    __tablename__ = "executions"
    run_id = mapped_column(ForeignKey("task_runs.id"), primary_key=True)
    phase = mapped_column(String(64), nullable=False)
    data = mapped_column(JSON, nullable=False)


class Node(Registry, Base):
    __tablename__ = "execution_nodes"
    os_family = mapped_column(String(12), nullable=True)
    supported_projects = mapped_column(JSON, nullable=True)
    id = mapped_column(String(64), primary_key=True)
    capabilities = mapped_column(JSON, nullable=False)
    heartbeat = mapped_column(DateTime(timezone=True), nullable=False)

class NodeNonce(Base):
    __tablename__ = "node_nonces"
    digest = mapped_column(String(64), primary_key=True)
    expires_at = mapped_column(DateTime(timezone=True), nullable=False, index=True)


from .usage import Usage as Usage  # noqa: E402
