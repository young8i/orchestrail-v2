"""RFC §2 核心数据库模型定义（Task / TaskRevision / TaskRun / Decision / Artifact / Delivery）。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class ProjectRow(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness_status: Mapped[str] = mapped_column(String(32), nullable=False, default="READY")
    repos_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    checks_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")


class TaskRow(Base):
    __tablename__ = "tasks"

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
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TaskRevisionRow(Base):
    __tablename__ = "task_revisions"
    __table_args__ = (
        CheckConstraint("fix_rounds_used <= fix_rounds_limit", name="ck_fix_rounds_bound"),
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


class TaskRunRow(Base):
    __tablename__ = "task_runs"
    __table_args__ = (
        Index(
            "uq_active_run_per_task",
            "task_id",
            unique=True,
            sqlite_where=text("status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"),
            postgresql_where=text("status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"),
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DecisionRow(Base):
    __tablename__ = "decisions"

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
    __tablename__ = "artifacts"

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

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    delivery_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="REAL")
    repo_key: Mapped[str] = mapped_column(String(64), nullable=False)
    action_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    tested_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    target_branch: Mapped[str] = mapped_column(String(64), nullable=False)
    mr_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mr_url: Mapped[str | None] = mapped_column(String(256), nullable=True)
    repo_status: Mapped[str] = mapped_column(String(32), nullable=False)
    merge_state: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")
    summary: Mapped[str] = mapped_column(Text, nullable=False)


class TaskTimelineEventRow(Base):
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
    """实时权限控制表（模拟外部 IAM / 仓库访问权，支持撤权即时生效验证）。"""

    __tablename__ = "user_access"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    can_read_material: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    revoke_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
