"""wave0

Revision ID: 0001
Revises:
Create Date: 2026-12-25 18:58:38.760136

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "emergency_halts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("scope_type", sa.String(length=128), nullable=False),
        sa.Column("scope_id", sa.String(length=128), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=128), nullable=False),
        sa.Column("actor_id", sa.String(length=128), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("scope_type IN ('PROJECT','GLOBAL')"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope_type", "scope_id"),
    )
    op.create_table(
        "idempotency_operations",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("actor_user_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("payload_hash", sa.String(length=128), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column("response_json", sa.JSON(), nullable=False),
        sa.CheckConstraint("http_status BETWEEN 100 AND 599"),
        sa.PrimaryKeyConstraint("org_id", "operation_id"),
    )
    op.create_table(
        "projects",
        sa.Column("policy_updated_by", sa.String(length=128), nullable=True),
        sa.Column("policy_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("policy_version", sa.String(length=64), nullable=False),
        sa.Column("readiness_status", sa.String(length=32), nullable=False),
        sa.Column("repos_json", sa.Text(), nullable=False),
        sa.Column("checks_json", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "users",
        sa.Column("oidc_issuer", sa.String(length=256), nullable=True),
        sa.Column("oidc_subject", sa.String(length=256), nullable=True),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("email", sa.String(length=128), nullable=False),
        sa.Column("dept", sa.String(length=128), nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("oidc_issuer", "oidc_subject"),
    )
    op.create_table(
        "policy_packs",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("optional_checks_json", sa.JSON(), nullable=False),
        sa.Column("change_reason", sa.String(length=128), nullable=False),
        sa.Column("updated_by", sa.String(length=128), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version > 0"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "version"),
    )
    op.create_table(
        "project_roles",
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("user_id", "project_id", "role"),
    )
    op.create_table(
        "sessions",
        sa.Column("sandbox", sa.Boolean(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("token_hash"),
    )
    op.create_table(
        "tasks",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("owner_name", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("external_source", sa.String(length=256), nullable=False),
        sa.Column("current_revision_id", sa.String(length=64), nullable=False),
        sa.Column("active_run_id", sa.String(length=64), nullable=True),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("stage_label", sa.String(length=64), nullable=False),
        sa.Column("closure_state", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tasks_owner_user_id"), "tasks", ["owner_user_id"], unique=False)
    op.create_table(
        "task_revisions",
        sa.Column("parent_revision_id", sa.String(length=64), nullable=True),
        sa.Column("source_refs_json", sa.JSON(), nullable=True),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("pinned_policy_release_id", sa.String(length=64), nullable=False),
        sa.Column("fix_rounds_used", sa.Integer(), nullable=False),
        sa.Column("fix_rounds_limit", sa.Integer(), nullable=False),
        sa.Column("acceptance_criteria_json", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "fix_rounds_used >= 0 AND fix_rounds_limit = 3 AND fix_rounds_used <= fix_rounds_limit",
            name="ck_fix_rounds_bound",
        ),
        sa.ForeignKeyConstraint(
            ["parent_revision_id"],
            ["task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "id"),
        sa.UniqueConstraint("task_id", "revision_no", name="uq_task_revision_no"),
    )
    op.create_index(op.f("ix_task_revisions_task_id"), "task_revisions", ["task_id"], unique=False)
    op.create_table(
        "task_timeline_events",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("task_sequence", sa.Integer(), nullable=False),
        sa.Column("tag", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "task_sequence", name="uq_task_seq"),
    )
    op.create_index(
        op.f("ix_task_timeline_events_task_id"), "task_timeline_events", ["task_id"], unique=False
    )
    op.create_table(
        "user_access",
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("can_read_material", sa.Boolean(), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False),
        sa.Column("revoke_reason", sa.String(length=256), nullable=True),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("user_id", "task_id"),
    )
    op.create_table(
        "repo_write_grants",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("repo_key", sa.String(length=128), nullable=False),
        sa.Column("grant_scope", sa.String(length=128), nullable=False),
        sa.Column("source_ref", sa.String(length=128), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("expires_at > granted_at"),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id", "revision_id"],
            ["task_revisions.task_id", "task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "task_runs",
        sa.Column("workflow_exec_id", sa.String(length=128), nullable=True),
        sa.Column("safe_stop_evidence_ref", sa.String(length=128), nullable=True),
        sa.Column("last_event_seq", sa.Integer(), nullable=True),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("run_no", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempt_fence_token", sa.Integer(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("attempt_fence_token > 0"),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id", "revision_id"],
            ["task_revisions.task_id", "task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", "id"),
    )
    op.create_index(op.f("ix_task_runs_task_id"), "task_runs", ["task_id"], unique=False)
    op.create_index(
        "uq_active_run_per_task",
        "task_runs",
        ["task_id"],
        unique=True,
        sqlite_where=sa.text(
            "status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"
        ),
        postgresql_where=sa.text(
            "status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"
        ),
    )
    op.create_table(
        "artifacts",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("step_id", sa.String(length=128), nullable=True),
        sa.Column("storage_bucket", sa.String(length=128), nullable=True),
        sa.Column("object_key", sa.String(length=128), nullable=True),
        sa.Column("sha256", sa.String(length=128), nullable=True),
        sa.Column("user_access_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("audit_retain_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("tested_commits_hash", sa.String(length=128), nullable=False),
        sa.Column("sanitization_status", sa.String(length=32), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("evidence_missing_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("sanitization_status IN ('CLEAN','QUARANTINED','REPLACED')"),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["task_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_artifacts_task_id"), "artifacts", ["task_id"], unique=False)
    op.create_table(
        "decisions",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("target_ref", sa.String(length=128), nullable=True),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("decision_type", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("todo_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("binding_hash", sa.String(length=128), nullable=False),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["task_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_decisions_owner_user_id"), "decisions", ["owner_user_id"], unique=False)
    op.create_index(op.f("ix_decisions_task_id"), "decisions", ["task_id"], unique=False)
    op.create_table(
        "fix_round_ledger",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("trigger_source", sa.String(length=128), nullable=False),
        sa.Column("first_write_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("repos_touched_json", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.String(length=128), nullable=True),
        sa.CheckConstraint("round_no BETWEEN 1 AND 3"),
        sa.ForeignKeyConstraint(
            ["revision_id", "run_id"],
            ["task_runs.revision_id", "task_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["task_runs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", "round_no"),
    )
    op.create_table(
        "outbox_commands",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("command_type", sa.String(length=128), nullable=False),
        sa.Column("command_key", sa.String(length=128), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("dispatch_status", sa.String(length=128), nullable=False),
        sa.Column("ack_receipt_json", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["task_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("command_key"),
    )
    op.create_table(
        "plan_versions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("plan_no", sa.Integer(), nullable=False),
        sa.Column("plan_artifact_ref", sa.String(length=128), nullable=False),
        sa.Column("testcase_artifact_ref", sa.String(length=128), nullable=False),
        sa.Column("repo_scope_json", sa.JSON(), nullable=False),
        sa.Column("repo_baselines_json", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=128), nullable=False),
        sa.CheckConstraint("plan_no > 0"),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["task_runs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "plan_no"),
    )
    op.create_table(
        "test_service_leases",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("tested_commits_hash", sa.String(length=128), nullable=False),
        sa.Column("node_id", sa.String(length=128), nullable=False),
        sa.Column("endpoint_token_hash", sa.String(length=128), nullable=False),
        sa.Column("snapshot_manifest_ref", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=128), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(ready_at IS NULL AND expires_at IS NULL) OR (ready_at IS NOT NULL AND expires_at IS NOT NULL AND expires_at > ready_at)"
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "run_id"],
            ["task_runs.revision_id", "task_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["task_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id", "revision_id"],
            ["task_revisions.task_id", "task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("endpoint_token_hash"),
    )
    op.create_table(
        "deliveries",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("decision_id", sa.String(length=64), nullable=False),
        sa.Column("mode", sa.String(length=128), nullable=False),
        sa.Column("binding_hash", sa.String(length=128), nullable=False),
        sa.CheckConstraint("mode IN ('SIMULATION','REAL')"),
        sa.ForeignKeyConstraint(
            ["decision_id"],
            ["decisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["task_runs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "mode"),
    )
    op.create_table(
        "delivery_repositories",
        sa.Column("target_head", sa.String(length=128), nullable=True),
        sa.Column("previous_mr_ref", sa.String(length=128), nullable=True),
        sa.Column("verified_mr_ref", sa.String(length=128), nullable=True),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("delivery_id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("repo_key", sa.String(length=64), nullable=False),
        sa.Column("action_kind", sa.String(length=32), nullable=False),
        sa.Column("tested_commit", sa.String(length=64), nullable=False),
        sa.Column("target_branch", sa.String(length=64), nullable=False),
        sa.Column("mr_ref", sa.String(length=64), nullable=True),
        sa.Column("mr_url", sa.String(length=256), nullable=True),
        sa.Column("repo_status", sa.String(length=32), nullable=False),
        sa.Column("merge_state", sa.String(length=32), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.CheckConstraint("action_kind IN ('CREATE_MR','UPDATE_MR','PLANNED_NOOP')"),
        sa.ForeignKeyConstraint(
            ["delivery_id", "mode"],
            ["deliveries.id", "deliveries.mode"],
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["task_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("delivery_id", "repo_key"),
    )
    op.create_index(
        op.f("ix_delivery_repositories_delivery_id"),
        "delivery_repositories",
        ["delivery_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_delivery_repositories_task_id"), "delivery_repositories", ["task_id"], unique=False
    )
    op.create_table(
        "delivery_attempts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("delivery_repo_id", sa.String(length=64), nullable=False),
        sa.Column("effect_type", sa.String(length=128), nullable=False),
        sa.Column("effect_key", sa.String(length=128), nullable=False),
        sa.Column("attempt_status", sa.String(length=128), nullable=False),
        sa.Column("remote_ref", sa.String(length=128), nullable=True),
        sa.ForeignKeyConstraint(
            ["delivery_repo_id"],
            ["delivery_repositories.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("delivery_repo_id", "effect_type", "effect_key"),
    )
    op.create_table(
        "delivery_observations",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("attempt_id", sa.String(length=64), nullable=False),
        sa.Column("remote_ref", sa.String(length=128), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("merge_state", sa.String(length=128), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["delivery_attempts.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION wave0_notify() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE item jsonb := COALESCE(to_jsonb(NEW),to_jsonb(OLD));
            BEGIN
                PERFORM pg_notify('orchestrail_changes',json_build_object(
                    'task',item->>'task_id','user',item->>'user_id',
                    'revoke',TG_TABLE_NAME='user_access' AND
                       (TG_OP='DELETE' OR (item->>'revoked')::boolean OR NOT (item->>'can_read_material')::boolean)
                )::text);
                RETURN NULL;
            END $$""")
        for table in ("user_access", "task_timeline_events", "decisions", "sessions"):
            op.execute(
                f"CREATE TRIGGER wave0_changes AFTER INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION wave0_notify()"
            )
        op.execute("""
            CREATE FUNCTION wave0_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'immutable record';
            END $$""")
        op.execute(
            "CREATE TRIGGER freeze_owner BEFORE UPDATE OF owner_user_id ON tasks FOR EACH ROW WHEN (OLD.owner_user_id IS DISTINCT FROM NEW.owner_user_id) EXECUTE FUNCTION wave0_immutable()"
        )
        op.execute(
            "CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON delivery_observations FOR EACH ROW EXECUTE FUNCTION wave0_immutable()"
        )
        op.execute(
            "ALTER TABLE test_service_leases ADD CONSTRAINT lease_duration CHECK (expires_at = ready_at + interval '24 hours')"
        )

        op.execute(
            "CREATE TRIGGER freeze_revision BEFORE UPDATE ON task_revisions FOR EACH ROW WHEN (OLD.goal IS DISTINCT FROM NEW.goal OR OLD.pinned_policy_release_id IS DISTINCT FROM NEW.pinned_policy_release_id) EXECUTE FUNCTION wave0_immutable()"
        )
        op.execute(
            "CREATE TRIGGER fence_monotonic BEFORE UPDATE ON task_runs FOR EACH ROW WHEN (NEW.attempt_fence_token < OLD.attempt_fence_token) EXECUTE FUNCTION wave0_immutable()"
        )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("delivery_observations")
    op.drop_table("delivery_attempts")
    op.drop_index(op.f("ix_delivery_repositories_task_id"), table_name="delivery_repositories")
    op.drop_index(op.f("ix_delivery_repositories_delivery_id"), table_name="delivery_repositories")
    op.drop_table("delivery_repositories")
    op.drop_table("deliveries")
    op.drop_table("test_service_leases")
    op.drop_table("plan_versions")
    op.drop_table("outbox_commands")
    op.drop_table("fix_round_ledger")
    op.drop_index(op.f("ix_decisions_task_id"), table_name="decisions")
    op.drop_index(op.f("ix_decisions_owner_user_id"), table_name="decisions")
    op.drop_table("decisions")
    op.drop_index(op.f("ix_artifacts_task_id"), table_name="artifacts")
    op.drop_table("artifacts")
    op.drop_index(
        "uq_active_run_per_task",
        table_name="task_runs",
        sqlite_where=sa.text(
            "status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"
        ),
        postgresql_where=sa.text(
            "status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"
        ),
    )
    op.drop_index(op.f("ix_task_runs_task_id"), table_name="task_runs")
    op.drop_table("task_runs")
    op.drop_table("repo_write_grants")
    op.drop_table("user_access")
    op.drop_index(op.f("ix_task_timeline_events_task_id"), table_name="task_timeline_events")
    op.drop_table("task_timeline_events")
    op.drop_index(op.f("ix_task_revisions_task_id"), table_name="task_revisions")
    op.drop_table("task_revisions")
    op.drop_index(op.f("ix_tasks_owner_user_id"), table_name="tasks")
    op.drop_table("tasks")
    op.drop_table("sessions")
    op.drop_table("project_roles")
    op.drop_table("policy_packs")
    op.drop_table("users")
    op.drop_table("projects")
    op.drop_table("idempotency_operations")
    op.drop_table("emergency_halts")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION wave0_notify()")
        op.execute("DROP FUNCTION wave0_immutable()")
