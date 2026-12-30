from typing import Literal
from pydantic import BaseModel, StrictBool, model_validator
from ..workspace.registry import PreviewMode, MANAGED, HEADLESS
from . import inputs as i
from .simulation import Confirm
from .wave2_types import Repository


class Execute(Confirm):
    resume_missing_only: StrictBool = False
    repo_keys: list[i.Id] | None = None


class StopBody(i.Expected):
    reason: i.Text


class Terminate(StopBody, i.LegacyPlan):
    pass


class Refresh(i.Input):
    repo_keys: list[i.Id] | None = None


class Result(BaseModel):
    operation_id: str
    state_version: int


class Stopped(Result):
    delivery_id: str
    status: Literal["STOPPED_BEFORE_WRITE"]
    real_remote_writes: Literal[0]


class Terminated(Result):
    delivery_id: str
    delivery_status: Literal["PARTIAL_TERMINATED"]
    counts_as_success: Literal[False]
    can_enter_acceptance: Literal[False]
    legacy_mrs_preserved: list[i.Legacy]


class RepoResult(Repository):
    repo_status: str
    real_remote_writes: int
    mr_ref: str | None
    mr_url: str | None
    merge_state: str
    observed_at: str | None


class ExecutionResult(Result):
    delivery_id: str
    mode: Literal["REAL"]
    delivery_status: Literal[
        "APPROVED_PENDING_EXEC",
        "IN_PROGRESS",
        "ALL_VERIFIED",
        "PAUSED_WRITE_UNKNOWN",
        "PARTIAL_READY_FOR_DECISION",
        "STOPPED_BEFORE_WRITE",
        "PARTIAL_TERMINATED",
    ]
    real_remote_writes: int
    can_enter_acceptance: bool
    acceptance_decision_id: str | None
    repositories: list[RepoResult]


class Reconciled(Result):
    delivery_id: str
    repo_key: str
    reconcile_outcome: Literal["MR_VERIFIED", "CONFIRMED_NOT_APPLIED", "UNKNOWN_BLOCKED"]
    repo_status: str
    mr_ref: str | None
    mr_url: str | None
    remote_head_sha: str | None
    observed_at: str
    real_remote_writes: Literal[0]
    can_enter_acceptance: bool


class Observation(BaseModel):
    repo_key: str
    mr_ref: str
    merge_state: Literal["OPENED", "CLOSED", "MERGED", "UNKNOWN"]
    observed_at: str
    last_verified_at: str | None
    refresh_succeeded: bool
    error_reason: str | None = None


class RefreshResult(BaseModel):
    delivery_id: str
    repositories: list[Observation]
    operation_id: str


class Restart(i.Expected):
    previous_lease_id: i.Id


class Preview(BaseModel):
    lease_id: str
    status: str
    preview_path: str | None
    tested_commits_hash: str
    snapshot_manifest_ref: str
    ready_at: str
    expires_at: str
    remaining_seconds: int
    can_restart: bool
    restore_unavailable_reason: str | None


class Restarted(Preview):
    state_version: int
    operation_id: str


class Access(BaseModel):
    preview_service_accessible: bool
    test_report_accessible: bool
    all_required_mrs_accessible: bool
    missing_access_items: list[str]


class Overdue(BaseModel):
    waiting_since: str
    days_elapsed: int
    reminder_stage: str
    is_overdue: bool


class AcceptanceRepo(BaseModel):
    target_branch: str | None = None
    repo_key: str
    action_kind: str
    tested_commit: str
    mr_ref: str | None
    mr_url: str | None
    merge_state: str
    observed_at: str | None
    owner_can_access_mr: bool


class Workspace(BaseModel):
    preview_mode: PreviewMode = MANAGED

    @model_validator(mode="before")
    @classmethod
    def from_lease(cls, data):
        if not isinstance(data, dict):
            return data
        preview = data["preview_service"]
        if not isinstance(preview, dict):
            return data
        frozen = preview.get("workspace_metadata") or {}
        mode = frozen.get("preview_mode", data.get("preview_mode", MANAGED))
        branches = frozen.get("target_branches", {})
        repos = [
            dict(repo, target_branch=branches.get(repo["repo_key"], repo.get("target_branch")))
            for repo in data["repositories"]
        ]
        if mode == HEADLESS:
            preview = dict(preview, status="NOT_APPLICABLE", preview_path=None,
                           can_restart=False, remaining_seconds=0)
            checks = data["access_checks"]
            data = dict(data, access_checks=dict(
                checks, preview_service_accessible=True,
                missing_access_items=[k for k in checks["missing_access_items"] if k != "preview"],
            ))
        return dict(data, preview_mode=mode, preview_service=preview, repositories=repos)

    task_id: str
    revision_id: str
    run_id: str
    delivery_id: str
    state_version: int
    acceptance_decision_id: str
    acceptance_todo_version: int
    can_submit_acceptance: bool
    access_checks: Access
    preview_service: Preview
    test_report_summary: dict[str, int | bool | str]
    review_summary: dict[str, str]
    repositories: list[AcceptanceRepo]
    overdue_status: Overdue
    next_revision_draft: dict[str, bool | str | None]


class Ack(i.Input):
    acknowledged: StrictBool
    strategy: i.Text
    note: i.Text


class Reopen(StopBody):
    reopen_mode: Literal["FIX_ORIGINAL_REVISION", "NEW_REVISION"]
    unmerged_mr_dependency_ack: Ack | None = None
    new_revision_goal: i.Text | None = None
    new_acceptance_criteria: list[i.AC] | None = None


class Reopened(Result):
    task_id: str
    reopen_id: str
    reopen_mode: str
    active_revision_id: str
    revision_no: int


class Retention(BaseModel):
    task_id: str
    closure_state: str
    closed_at: str | None
    user_access_until: str | None
    user_access_expired: bool
    audit_retain_until: str | None
    audit_hold: bool
    policy_source: str
