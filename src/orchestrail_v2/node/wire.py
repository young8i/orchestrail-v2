"""All public node and browser projections are explicit allowlists."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints

type NodeOsFamily = Literal["darwin", "linux", "windows"]
BrowserRunnerMode = Literal["playwright_chromium", "ego_lite", "deterministic_stub"]
BrowserProfilePolicy = Literal["ISOLATED_EPHEMERAL", "NAMED_TEST_PROFILE"]
ExecutionNodeStatus = Literal["ONLINE", "DRAINING", "OFFLINE"]
NodeDeploymentMode = Literal["LOCAL_ISOLATED", "REMOTE_NODE"]
DispatchMode = Literal["LOCAL_TICK", "TEMPORAL"]
NodeId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
LeaseId = Annotated[str, StringConstraints(pattern="^[0-9a-f]{32}$")]
Slots = Annotated[int, Field(strict=True, ge=0, le=256)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectSupport(Input):
    os_family: NodeOsFamily | None = None
    supported_projects: list[NodeId] | None = None


class Register(ProjectSupport):
    node_id: NodeId
    deployment_mode: NodeDeploymentMode
    temporal_task_queue: str
    capabilities: list[str] = Field(max_length=32)
    browser_runners: list[BrowserRunnerMode]
    max_concurrency: Slots = Field(gt=0)
    docker_ready: StrictBool
    preview_proxy_endpoint: str | None = None


class Heartbeat(ProjectSupport):
    active_runs: Slots
    docker_ready: StrictBool
    browser_runners: list[BrowserRunnerMode]
    active_lease_ids: list[LeaseId] = Field(max_length=4096)


class NodeHeartbeat(Heartbeat):
    node_id: NodeId


class Registration(BaseModel):
    node_id: str
    status: ExecutionNodeStatus
    heartbeat_interval_seconds: int
    lease_ttl_seconds: int


class HeartbeatAck(BaseModel):
    node_id: str
    desired_status: Literal["ONLINE", "DRAINING"]
    expired_lease_ids: list[str]


class ExecutionNodesSummaryStats(BaseModel):
    online: int
    draining: int
    offline: int
    total_slots: int
    used_slots: int


class DrainExecutionNodeRequest(Input):
    action: Literal["DRAIN", "RESUME"]
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class DrainExecutionNodeResponse(BaseModel):
    node_id: str
    status: ExecutionNodeStatus
    active_runs: int
    operation_id: str


class TemporalDispatchRef(BaseModel):
    dispatch_mode: DispatchMode
    namespace: str | None = None
    task_queue: str | None = None
    workflow_id: str | None = None
    workflow_run_id: str | None = None
    outbox_status: Literal["PENDING", "DISPATCHING", "ACKED", "RECONCILING", "FAILED"]
    last_dispatched_at: datetime | None = None


class ExecutionError(BaseModel):
    code: str
    message: str
    retryable: bool
    counts_against_fix_limit: Literal[False]
    occurred_at: datetime | None = None


class NodeExecutionError(ExecutionError):
    node_id: str | None = None
    last_heartbeat_at: datetime | None = None


class BrowserExecutionError(ExecutionError):
    runner_mode: BrowserRunnerMode
    auto_retry_suppressed: bool = True
    interrupted_ac_id: str | None = None
    task_space_name: str | None = None
    profile_policy: BrowserProfilePolicy | None = None
    reason: str | None = None


class BrowserRunEvidence(BaseModel):
    runner_mode: BrowserRunnerMode
    runner_version: str | None = None
    profile_policy: BrowserProfilePolicy | None = None
    task_space_name: str | None = None
    user_takeover_detected: bool
    finished_cleanly: bool
    sanitized_screenshot_count: int
    quarantined_count: int


class ExecutionNodeUpdated(BaseModel):
    task_id: str
    run_id: str
    node_id: str
    node_status: ExecutionNodeStatus
    dispatch_mode: DispatchMode
    browser_runner_mode: BrowserRunnerMode
    phase: str
    state_version: int
