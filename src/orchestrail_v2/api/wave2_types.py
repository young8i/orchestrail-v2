"""Response types shared with the generated client."""

from ..ai import wire as ai
from typing import Literal
from datetime import datetime
from ..node import wire as nw
from ..workspace.registry import PreviewMode
from ..runner.profile import CommandSlot
from pydantic import BaseModel


class ImpactView(BaseModel):
    id: str
    kind: str
    assessment: str
    old: dict[str, str] | None = None
    new: dict[str, str] | None = None
    repo_key: str | None = None
    todo_version: int


class ConflictFile(BaseModel):
    repo_key: str
    file_path: str
    conflict_type: str
    summary: str


class StepResult(BaseModel):
    operation_id: str
    state_version: int
    stage: str
    handover_status: Literal["WAITING_AGENT_STOP", "AVAILABLE", "RETURN_CONFLICT"] | None = None
    conflict_files: list[ConflictFile] | None = None
    diff_summary: str | None = None
    action: str | None = None
    status: str | None = None
    task_id: str | None = None
    run_id: str | None = None
    safe_stop_evidence_ref: str | None = None
    run_slot_released: bool | None = None
    review_id: str | None = None
    manual_changes: list[str] | None = None
    impact: ImpactView | None = None


class ExecutionView(ai.UsageView):
    node_id: str | None = None
    node_status: nw.ExecutionNodeStatus | None = None
    temporal_dispatch: nw.TemporalDispatchRef | None = None
    browser_runner_mode: nw.BrowserRunnerMode | None = None
    browser_profile_policy: nw.BrowserProfilePolicy | None = None
    last_node_error: nw.NodeExecutionError | None = None
    last_browser_error: nw.BrowserExecutionError | None = None
    role_profile: ai.RoleProfile | None = None
    sanitized_trace_steps: list[ai.SanitizedTraceStep] = []
    ai_budget: ai.AIBudgetSnapshot | None = None
    last_ai_error: ai.AIExecutionError | None = None
    stage: str
    state_version: int
    run_id: str | None
    phase: str | None = None
    node_online: bool | None = None
    confirmed_repos: list[str] = []
    writable_repos: list[str] = []
    impact: ImpactView | None = None
    workspaces: dict[str, str] | None = None
    conflict_files: list[str] = []
    optional_checks: dict[str, str] = {}
    available_actions: list[str] = []


class OperationView(BaseModel):
    operation_id: str
    action: str
    status: Literal["PENDING", "SUCCEEDED", "FAILED", "UNKNOWN"]
    retryable: bool


class Screenshot(BaseModel):
    id: str
    title: str


class PreviewLease(BaseModel):
    lease_id: str
    preview_path: str
    expires_at: datetime
    status: Literal["ACTIVE", "EXPIRED"]
    tested_commits_hash: str


class ACResult(BaseModel):
    ac_id: str
    status: str
    expected: str
    actual: str
    failure_reason: str | None = None
    sanitized_screenshots: list[Screenshot]
    quarantined_count: int


type CommandStepStatus = Literal[
    "PASS", "ENV_COMMAND_ERROR", "COMMAND_TIMEOUT", "COMMAND_NOT_ALLOWED",
    "BUILD_COMPILE_FAILURE", "TEST_ASSERTION_FAILURE", "LINT_FAILURE", "QUARANTINED",
]


class CommandStepResult(BaseModel):
    step_id: str
    repo_key: str
    slot: CommandSlot
    status: CommandStepStatus
    exit_code: int | None
    duration_ms: int
    failure_category: Literal["ENV_INTERRUPTED", "FUNCTIONAL_FAILURE", "EVIDENCE_INCOMPLETE"] | None
    counts_against_fix_limit: Literal[False]
    sanitization_status: Literal["CLEAN", "QUARANTINED"]
    log_artifact_id: str | None
    truncated: bool
    summary: str


class CommandLogView(BaseModel):
    artifact_id: str
    task_id: str
    run_id: str
    round_no: int
    repo_key: str
    slot: CommandSlot
    tested_commits_hash: str
    exit_code: int | None
    duration_ms: int
    sanitization_status: Literal["CLEAN"]
    truncated: bool
    content: str


class Round(BaseModel):
    preview_mode: PreviewMode | None = None
    command_steps: list[CommandStepResult] | None = None
    executed_node_id: str | None = None
    browser_run: nw.BrowserRunEvidence | None = None
    round_no: int
    run_id: str
    tested_commits_map: dict[str, str]
    tested_commits_hash: str
    lease_id: str
    outcome_category: Literal[
        "PASS", "ENV_INTERRUPTED", "FUNCTIONAL_FAILURE", "EVIDENCE_INCOMPLETE"
    ]
    env_retry_limit: Literal[1] = 1
    manual_code_edit: bool = False
    env_retry_count: int
    counts_against_fix_limit: bool
    ac_results: list[ACResult]
    testcase_digest: str


class Reports(BaseModel):
    preview_lease: PreviewLease | None = None
    fix_rounds_used: int
    fix_rounds_limit: Literal[3]
    rounds: list[Round]


class Issue(BaseModel):
    id: str
    issue_id: str
    severity: str
    repo_key: str
    title: str
    detail: str
    status: str


class ObjectionRecord(BaseModel):
    id: str
    issue_id: str
    facts: str
    testcase_ref: str
    rationale: str
    submitted_at: datetime
    status: str


class Review(ai.UsageView):
    role_profile: Literal["INDEPENDENT_REVIEWER"] | None = None
    heterogeneous_model: bool | None = None
    isolated_session_id: str | None = None
    review_id: str
    reviewer_profile: str
    reviewer_identity: str
    reviewed_commits_map: dict[str, str]
    covers_manual_changes: bool
    verdict: Literal["PASS", "CHANGES_REQUESTED", "INCOMPLETE"]
    blocking_issues: list[Issue]
    advisory_notes: list[Issue]
    objections: list[ObjectionRecord]
    refs: list[str]


class Repository(BaseModel):
    repo_key: str
    action_kind: Literal["CREATE_MR", "UPDATE_MR", "PLANNED_NOOP"]
    source_branch: str | None = None
    re_delivery_branch: (
        Literal[
            "INITIAL_CREATE",
            "UPDATE_OPEN_MR",
            "CREATE_AFTER_MERGED",
            "CREATE_AFTER_CLOSED",
            "BLOCKED_EXTERNAL_COMMITS",
            "BLOCKED_UNKNOWN_OR_CONFLICT",
            "REUSE_UNCHANGED_MR",
        ]
        | None
    ) = None
    previous_mr_url: str | None = None
    external_commit_count: int | None = None
    previous_mr_ref: str | None = None
    previous_mr_state: str | None = None
    expected_source_head_sha: str | None = None
    remote_source_head_sha: str | None = None
    current_target_head: str | None = None
    has_acceptance_access: bool | None = None
    blocking_code: str | None = None
    tested_commit: str
    target_branch: str
    frozen_target_head: str
    has_delivery_permission: bool


class SimulatedRepo(Repository):
    status: Literal["SIMULATED", "PLANNED_NOOP"]
    mr_ref: None
    mr_url: None
    real_remote_writes: Literal[0]


class Preflight(BaseModel):
    approval_ttl_seconds: int | None = None
    no_auto_merge_notice: str | None = None
    reused_checks_from_stop_or_expiry: bool = False
    previous_delivery_context: dict[str, str] | None = None
    task_id: str
    revision_id: str
    run_id: str
    decision_id: str | None
    preflight_id: str
    state_version: int
    delivery_mode: Literal["SIMULATION", "REAL"]
    ready: bool
    binding_hash: str
    expires_at: datetime
    repositories: list[Repository]
    checks_summary: dict[str, str | bool]
    blocking_items: list[str]


class RepoGrant(BaseModel):
    repo_key: str
    has_write_grant: bool


class TestcaseSummary(BaseModel):
    id: str
    title: str
    expected_result: str


class AddRepo(BaseModel):
    repo_key: str
    previous_role: str
    baseline_sha: str
    reason: str
    impact_scope: str
    plan_diff: str
    extra_testcases: list[TestcaseSummary]
    repo_grants: list[RepoGrant]
    range_confirmed: bool


class RepoChange(BaseModel):
    repo_key: str
    old_baseline: str
    new_baseline: str
    affected_commits: list[str]
    affected_files: list[str]
    diff_summary: str


class BaselineImpact(BaseModel):
    impact_level: Literal["UNKNOWN_IMPACT", "CLEAR_IMPACT", "NO_IMPACT"]
    repo_changes: list[RepoChange]
    plan_adjustment_summary: str
    affected_testcases: list[str]


class ModuleImpact(BaseModel):
    module_name: str
    stakeholders: str
    behavior_diff: str
    related_apis: list[str]


class Option(BaseModel):
    id: str
    title: str
    description: str
    extra_tests: list[str]
    residual_risk: str


class BizImpact(BaseModel):
    affected_modules: list[ModuleImpact]
    evidence_summary: str
    unknown_points: list[str]
    options: list[Option]


class DecisionContext(BaseModel):
    add_repo: AddRepo | None = None
    baseline_impact: BaselineImpact | None = None
    biz_impact: BizImpact | None = None


class Barrier(BaseModel):
    repo_key: str
    stream_id: str
    stopped: bool
    acked_at: datetime | None = None


class Handover(BaseModel):
    status: Literal["AVAILABLE", "WAITING_AGENT_STOP", "IN_HANDOVER", "RETURN_CONFLICT"]
    can_write_repos: bool
    missing_write_repos: list[str]
    allowed_repos: list[str]
    repo_keys: list[str]
    fence_token: int
    stop_barriers: list[Barrier]
    workspace_path: str | None = None
    branch_name: str | None = None
    baseline_map: dict[str, str]
    stopped_at: datetime | None = None
    diff_summary: str
    conflict_files: list[ConflictFile]
    last_operation_id: str | None = None


class Precheck(BaseModel):
    key: str
    label: str
    passed: bool
    detail: str | None = None


class CancelStage(BaseModel):
    key: str
    label: str
    status: Literal["DONE", "IN_PROGRESS", "PENDING"]


class LostNode(BaseModel):
    node_id: str
    run_id: str
    last_heartbeat: datetime
    reason: str


class Closure(BaseModel):
    kind: Literal[
        "PLANNED_NOOP",
        "CANCELLED",
        "FAILED",
        "SIMULATED",
        "COMPLETED",
        "ACCEPTANCE_ABANDONED",
        "PARTIAL_TERMINATED",
    ]
    reason: str
    closed_at: datetime
    counts_as_success: bool


class ExecutionControl(BaseModel):
    run_status: str
    pause_prechecks: list[Precheck] = []
    resume_prechecks: list[Precheck] = []
    cancel_stages: list[CancelStage] = []
    pending_external_ops: Literal[False] = False
    node_lost_info: LostNode | None = None
    terminal_closure: Closure | None = None


class QuarantineDetail(BaseModel):
    artifact_id: str
    task_id: str
    run_id: str
    step_id: str
    tested_commits_hash: str
    sanitization_reason: str
    sensitive_categories: list[str]
    restricted_preview_text: str
    replacement_artifact_id: str | None
    replacement_summary: str | None
    status: Literal["PENDING_REVIEW"]
    cache_control: Literal["no-store"]


class CopyResult(BaseModel):
    artifact_id: str
    passed: bool
    verified: bool
    status: Literal["VERIFIED_REPLACED", "KEPT_QUARANTINED"]
    operation_id: str
