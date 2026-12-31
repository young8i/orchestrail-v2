from datetime import UTC, datetime
from typing import Annotated, Literal

from ..ai import wire as ai
from ..node.wire import ExecutionNodeUpdated, NodeOsFamily
from ..workspace.registry import RepoTopology, GitTransportPolicy, PreviewMode, RepoRole, WorkspaceKind
from ..runner.profile import CommandSlot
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
    can_manage_project_onboarding: bool = False
    real_delivery_pilot_projects: list[str] = []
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
    milestone: Literal["V2-3"]
    server_time: Timestamp


DispatchMode = Literal["LOCAL_TICK", "TEMPORAL"]
BrowserRunnerMode = Literal["playwright_chromium", "ego_lite", "deterministic_stub"]


class Health(BaseModel):
    default_project_id: str | None = None
    workspace_scope_summary: str | None = None
    dispatch_mode: DispatchMode = "LOCAL_TICK"
    default_browser_runner: BrowserRunnerMode = "playwright_chromium"
    available_browser_runners: list[BrowserRunnerMode] = []
    default_delivery_mode: i.Mode = "SIMULATION"
    ai_executor_mode: ai.ExecutorMode = "deterministic"
    auth_mode: Literal["sandbox", "oidc", "oidc_only"]
    allow_sandbox_auth: bool
    oidc_login_url: str | None
    real_delivery_enabled: bool
    status: str
    milestone: Literal["V2-3"]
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
    closure_state: str | None = None
    active_delivery_id: str | None = None
    delivery_status: str | None = None
    approval_expires_at: str | None = None
    delivery_decision_id: str | None = None
    delivery_preflight_id: str | None = None
    delivery_binding_hash: str | None = None
    is_overdue: bool | None = None
    overdue_days: int | None = None
    can_decide: bool
    readonly_workspace_only: bool
    active_run_id: str | None
    current_revision_id: str
    review_required: bool | None


class Revision(i.DraftFields, i.BrowserOptions):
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
    executor_mode: ai.ExecutorMode | None = None
    model_id: str | None = None
    total_tokens: int | None = None
    cost_usd: str | None = None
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
    source_branch: str | None = None
    frozen_target_head: str | None = None
    previous_mr_ref: str | None = None
    previous_mr_state: str | None = None
    expected_source_head_sha: str | None = None
    remote_source_head_sha: str | None = None
    owner_can_access_mr: bool | None = None
    observed_at: str | None = None
    last_verified_at: str | None = None
    re_delivery_branch: str | None = None
    delivery_status: str | None = None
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


class ProjectSummary(BaseModel):
    project_id: str
    name: str
    readiness_status: str
    repo_topology: RepoTopology
    repo_count: int
    default_delivery_mode: i.Mode = "SIMULATION"
    real_delivery_allowed: bool = False
    preview_mode: PreviewMode
    transport_policy: GitTransportPolicy
    policy_version: str


class Projects(BaseModel):
    actor: User
    items: list[ProjectSummary]
    default_project_id: str | None = None


class CommandSummary(BaseModel):
    repo_key: str
    slot: CommandSlot
    display_command: str
    timeout_seconds: int
    required: bool


class CommandProfileSummary(BaseModel):
    profile_version: str
    config_source: Literal["CONTROL_PLANE_ALLOWLIST"]
    preview_mode: PreviewMode
    steps: list[CommandSummary]


class ProjectRepo(BaseModel):
    display_name: str | None = None
    repo_role: RepoRole | None = None
    workspace_kind: WorkspaceKind | None = None
    remote_origin_redacted: str | None = None
    project_path: str | None = None
    transport_policy: GitTransportPolicy | None = None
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


class ExecutionNodeSummary(BaseModel):
    os_family: NodeOsFamily | None = None
    supported_projects: list[str] | None = None
    node_id: str
    status: Literal["ONLINE", "DRAINING", "OFFLINE"]
    deployment_mode: Literal["LOCAL_ISOLATED", "REMOTE_NODE"]
    temporal_task_queue: str
    capabilities: list[str]
    browser_runners: list[BrowserRunnerMode]
    max_concurrency: int
    active_runs: int
    docker_ready: bool
    last_heartbeat_at: Timestamp


class Readiness(BaseModel):
    repo_topology: RepoTopology | None = None
    preview_mode: PreviewMode | None = None
    transport_policy: GitTransportPolicy | None = None
    command_profile_summary: CommandProfileSummary | None = None
    real_delivery_allowed: bool = False
    default_delivery_mode: i.Mode = "SIMULATION"
    default_browser_runner: BrowserRunnerMode = "playwright_chromium"
    allowed_browser_runners: list[BrowserRunnerMode] = ["playwright_chromium"]
    execution_nodes: list[ExecutionNodeSummary] = []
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


class RepoNotification(BaseModel):
    task_id: str
    delivery_id: str
    repo_key: str
    repo_status: str
    delivery_status: str
    state_version: int


class LeaseNotification(BaseModel):
    task_id: str
    lease_id: str
    status: str
    ready_at: str
    expires_at: str


SSE_DATA = {
    "execution_node_updated": ExecutionNodeUpdated,
    "ai_execution_updated": ai.AIExecutionNotification,
    "delivery_repo_updated": RepoNotification,
    "acceptance_lease_updated": LeaseNotification,
    "timeline_event": TimelineEventData,
    "todo_updated": TodoUpdatedData,
    "permission_invalidated": PermissionInvalidatedData,
}
