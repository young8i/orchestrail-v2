from datetime import UTC, datetime
from typing import Annotated, Literal

from . import inputs as i, wave2_types as w2
from pydantic import AfterValidator, BaseModel

Timestamp = Annotated[
    datetime,
    AfterValidator(
        lambda value: value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    ),
]


class User(BaseModel):
    id: str
    name: str
    email: str
    dept: str
    org_id: str


class Capabilities(BaseModel):
    can_create_task: bool
    can_manage_project_policy: bool
    can_trigger_emergency_halt: bool
    can_verify_ops_safe_stop: bool
    can_review_quarantine: bool
    can_view_audit_logs: bool


class Me(BaseModel):
    user: User
    roles: list[str]
    capabilities: Capabilities
    milestone: Literal["V2-2"]
    server_time: Timestamp


class Health(BaseModel):
    status: str
    milestone: Literal["V2-2"]
    mode: Literal["CONTROL_PLANE"]
    git_delivery_integration: str
    external_mcp_required: Literal[False]


class Todo(BaseModel):
    decision_id: str
    task_id: str
    task_title: str
    project_id: str
    revision_id: str
    revision_no: int
    run_id: str
    decision_type: str
    title: str
    todo_version: int
    state_version: int
    binding_hash: str
    created_at: Timestamp
    expires_at: Timestamp | None
    readonly_phase_note: str


class Inbox(BaseModel):
    actor: User
    items: list[Todo]


class Pagination(BaseModel):
    page: int
    page_size: int
    total: int


class Task(BaseModel):
    id: str
    project_id: str
    owner_user_id: str
    owner_name: str
    title: str
    external_source: str
    stage_label: str
    state_version: int


class ListedTask(Task):
    current_revision_id: str
    revision_no: int
    active_run_id: str | None
    runs_count: int
    fix_rounds_used: int
    fix_rounds_limit: int
    access_revoked: bool
    blocked_reason: str | None
    updated_at: Timestamp


class Tasks(BaseModel):
    actor: User
    pagination: Pagination
    tasks: list[ListedTask]


class ViewedTask(Task):
    can_decide: bool
    readonly_workspace_only: bool
    active_run_id: str | None
    current_revision_id: str
    review_required: bool | None


class Revision(i.DraftFields):
    model_config = {"extra": "ignore"}
    delivery_mode: i.Mode | None
    workflow_release_id: str | None
    parent_revision_id: str | None
    change_reason: str | None = None
    id: str
    revision_no: int
    goal: str
    pinned_policy_release_id: str
    fix_rounds_used: int
    fix_rounds_limit: int
    acceptance_criteria: list[i.AC | dict]


class Run(BaseModel):
    approved_plan_id: str | None
    testing_started_at: Timestamp | None
    id: str
    run_no: int
    node_id: str
    status: str
    attempt_fence_token: int
    summary: str


class Decision(BaseModel):
    context: w2.DecisionContext | None = None
    target_ref: str | None
    expires_at: Timestamp | None
    run_id: str
    revision_id: str
    id: str
    decision_type: str
    title: str
    todo_version: int
    binding_hash: str


class Artifact(BaseModel):
    id: str
    run_id: str
    kind: str
    title: str
    sanitization_status: str
    visible_in_normal_view: bool
    evidence_missing_reason: str | None = None
    tested_commits_hash: str | None = None
    summary: str | None = None


class Repository(BaseModel):
    task_id: str
    delivery_id: str
    mode: Literal["SIMULATION", "REAL"]
    repo_key: str
    action_kind: Literal["CREATE_MR", "UPDATE_MR", "PLANNED_NOOP"]
    tested_commit: str
    target_branch: str
    mr_ref: str | None
    mr_url: str | None
    repo_status: str
    merge_state: str
    summary: str


class Stop(BaseModel):
    scope_type: str
    scope_id: str
    reason: str
    actor_id: str
    updated_at: Timestamp


class Detail(BaseModel):
    handover: w2.Handover | None = None
    execution_control: w2.ExecutionControl | None = None
    plan_versions: list[i.Plan]
    next_revision_draft: i.NextDraft | None
    emergency_halts: list[Stop]
    missing_admission_items: list[str]
    task: ViewedTask
    current_revision: Revision
    viewing_revision: Revision
    revision: Revision
    is_viewing_history: bool
    revisions: list[Revision]
    runs: list[Run]
    open_decisions: list[Decision]
    artifacts: list[Artifact]
    delivery_repositories: list[Repository]
    available_actions: list[str]


class Event(BaseModel):
    id: str
    run_id: str
    task_sequence: int
    tag: str
    title: str
    detail: str
    occurred_at: Timestamp


class Timeline(BaseModel):
    task_id: str
    last_sequence: int
    has_more: bool
    events: list[Event]


class Summary(BaseModel):
    pending_confirm: int
    unknown_reconcile: int
    partial: int
    verified_mr: int
    simulated: int


class Deliveries(BaseModel):
    actor: User
    summary: Summary
    repositories: list[Repository]


class ProjectRepo(BaseModel):
    baseline: str | None = None
    repo_key: str
    target_branch: str
    node: str
    status: str


class Check(BaseModel):
    key: str
    name: str
    kind: str
    enabled: bool


class Readiness(BaseModel):
    emergency_halts: list[Stop]
    project_id: str
    name: str
    policy_version: str
    policy_updated_by: str | None
    policy_updated_at: Timestamp
    readiness_status: str
    blocking_reasons: list[str]
    repositories: list[ProjectRepo]
    checks: list[Check]


class TimelineEventData(BaseModel):
    task_id: str
    run_id: str
    task_sequence: int
    tag: str
    title: Literal["任务时间线已更新"]


class TodoUpdatedData(BaseModel):
    task_id: str
    decision_id: str
    state_version: int
    todo_version: int
    action: Literal["REFRESH_REQUIRED"]


class PermissionInvalidatedData(BaseModel):
    type: Literal["PERMISSION_INVALIDATED"]
    task_id: str
    reason_code: Literal["PERMISSION_REVOKED"]
    occurred_at: Timestamp


SSE_DATA = {
    "timeline_event": TimelineEventData,
    "todo_updated": TodoUpdatedData,
    "permission_invalidated": PermissionInvalidatedData,
}
