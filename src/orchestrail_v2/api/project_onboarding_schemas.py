"""Management wire models. No request containing a bot value can serialize it."""

from typing import Annotated, Literal

from pydantic import (
    BaseModel, BeforeValidator, ConfigDict, Field, PlainValidator, WithJsonSchema, field_validator,
)

from ..diagnostics import PrivateDict
from ..runner.profile import Command
from ..workspace.registry import GitTransportPolicy, PreviewMode, RepoRole, RepoTopology
from .schemas import User

type ProjectSourceKind = Literal["BUILTIN_DEMO", "WEB_MANAGED", "CLI_MANAGED"]
type ProjectOnboardingStatus = Literal[
    "DRAFT", "VERIFIED", "ACTIVE_SIMULATION", "DISABLED", "REVOKED"
]
type LastVerifyStatus = Literal["UNVERIFIED", "PASS", "FAIL"]
type ProjectLifecycleAction = Literal["ENABLE_SIMULATION", "DISABLE", "WITHDRAW"]
type Step1CheckCode = Literal[
    "TRANSPORT_SECURITY", "OBSERVER_BOT_POLICY", "DELIVERY_BOT_POLICY",
    "TARGET_BRANCH_PROTECTION", "HUMAN_MEMBER_MAPPING", "R1_COMMAND_PROFILE",
]
type Step1CheckStatus = Literal["PASS", "FAIL", "SKIPPED"]
Role = Literal["DEVELOPER", "INDEPENDENT_SECURITY"]
Number = Annotated[int, Field(gt=0)]
Name = Annotated[str, Field(min_length=1, max_length=128)]
Reason = Annotated[str, Field(min_length=1, max_length=2048, pattern=r"\S")]


def private_input(value):
    if not (isinstance(value, str) and len(value) >= 16 and value.isascii()
            and value.isprintable() and " " not in value):
        raise ValueError("invalid bot binding")
    return PrivateDict(value=value)


WriteOnly = Annotated[
    PrivateDict, PlainValidator(private_input),
    WithJsonSchema({"type": "string", "format": "password", "minLength": 16, "writeOnly": True}),
    Field(exclude=True, repr=False),
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Pair(Input):
    delivery_token: WriteOnly
    observer_token: WriteOnly

    def take(self):
        return PrivateDict(delivery=self.delivery_token.pop("value"),
                           observer=self.observer_token.pop("value"))


class Connection(Input):
    transport_policy: GitTransportPolicy
    origin: str
    confirm_intranet_http_risk: Annotated[bool, BeforeValidator(lambda v: v is True)] = False
    ca_bundle_pem: str | None = Field(default=None, repr=False,
                                      json_schema_extra={"writeOnly": True})


class DraftConnection(Connection, Pair):
    project_path: str
    gitlab_project_id: Number


class AdminCommandStepInput(Command):
    reviewed_files: dict[str, str] = Field(min_length=1, repr=False)


class AdminCommandProfileInput(Input):
    profile_version: str
    config_source: Literal["CONTROL_PLANE_ALLOWLIST"]
    steps: list[AdminCommandStepInput] = Field(min_length=2, max_length=96)


class Rights(Input):
    write_repos: list[str]
    deliver_repos: list[str]
    accept_repos: list[str]


class MemberBindingInput(Input):
    actor_id: str
    gitlab_user_id: Number | None = None
    project_role: Role
    rights: Rights = Field(default_factory=lambda: Rights(
        write_repos=[], deliver_repos=[], accept_repos=[]
    ))


class MemberBindingView(MemberBindingInput):
    pass


class AdmissionFlags(Input):
    read_allowed: Literal[True] = True
    preview: bool = False
    report: Literal[True] = True


class BindingIds(Input):
    bot_user_id: Number
    delivery_token_id: Number
    observer_bot_id: Number
    observer_token_id: Number


class RepoInput(Input):
    repo_key: str
    display_name: Name
    project_path: str
    gitlab_project_id: Number
    target_branch: str
    node_selector: str
    repo_role: RepoRole = "MODIFIABLE"
    baseline: str | None = None


class CreateRepo(RepoInput, BindingIds, Pair):
    pass


class CreateProject(Connection):
    project_id: str
    name: Name
    policy_version: str
    preview_mode: PreviewMode
    admission_flags: AdmissionFlags
    repos: list[CreateRepo] = Field(min_length=1, max_length=16)
    member_bindings: list[MemberBindingInput] = Field(min_length=1)
    command_profile: AdminCommandProfileInput
    change_reason: Reason


class EditRepo(RepoInput):
    # A full form can resubmit IDs unchanged. Only a rotation can replace them.
    bot_user_id: Number | None = None
    delivery_token_id: Number | None = None
    observer_bot_id: Number | None = None
    observer_token_id: Number | None = None


class EditProject(Input):
    expected_config_version: Number
    name: Name | None = None
    policy_version: str | None = None
    preview_mode: PreviewMode | None = None
    admission_flags: AdmissionFlags | None = None
    repos: list[EditRepo] | None = Field(default=None, min_length=1, max_length=16)
    member_bindings: list[MemberBindingInput] | None = Field(default=None, min_length=1)
    command_profile: AdminCommandProfileInput | None = None
    transport_policy: GitTransportPolicy | None = None
    origin: str | None = None
    confirm_intranet_http_risk: Annotated[bool, BeforeValidator(lambda v: v is True)] = False
    ca_bundle_pem: str | None = Field(default=None, repr=False,
                                      json_schema_extra={"writeOnly": True})
    change_reason: Reason | None = None


class Rotation(BindingIds, Pair):
    repo_key: str


class RotateBots(Input):
    expected_config_version: Number
    rotations: list[Rotation] = Field(min_length=1, max_length=16)
    reason: Reason


class Lifecycle(Input):
    expected_config_version: Number
    action: ProjectLifecycleAction
    reason: Reason
    confirm_project_id: str | None = None


class VerifyProject(Input):
    repo_keys: list[str] | None = Field(default=None, min_length=1, max_length=16)


class InspectProject(Input):
    repo_key: str
    target_branch: str
    file_paths: list[str] = Field(default_factory=list, max_length=10)
    draft_connection: None = None

    @field_validator("file_paths")
    @classmethod
    def file_list(cls, value):
        from ..workspace.platform import relative

        for item in value:
            relative(item)
            if "%" in item:
                raise ValueError("noncanonical file path")
        if len(set(value)) != len(value):
            raise ValueError("duplicate file")
        return value


class InspectDraft(InspectProject):
    draft_connection: DraftConnection


class Step1Check(BaseModel):
    check_code: Step1CheckCode
    label: str
    status: Step1CheckStatus
    reason_code: Literal[
        "OBSERVER_SCOPE_TOO_WIDE", "DELIVERY_BOT_POLICY_INVALID", "TARGET_BRANCH_UNPROTECTED",
        "HUMAN_NOT_PROJECT_MEMBER", "UPSTREAM_UNREACHABLE_OR_401", "R1_REVIEWED_FILE_MISMATCH",
    ] | None
    summary: str
    remediation: str | None


class VerifiedRepository(BaseModel):
    repo_key: str
    project_path: str
    target_branch: str
    status: Literal["PASS", "FAIL"]
    checks: list[Step1Check] = Field(min_length=6, max_length=6)


class Step1VerifyReport(BaseModel):
    verify_id: str
    project_id: str
    config_version: int
    overall_status: Literal["PASS", "FAIL"]
    onboarding_status: ProjectOnboardingStatus
    verified_at: str
    duration_ms: int
    remote_writes: Literal[0]
    can_enable_simulation: bool
    repositories: list[VerifiedRepository]


class BotBindingState(BaseModel):
    delivery_configured: bool
    observer_configured: bool
    last_rotated_at: str | None


class AdminRepoConfigView(BaseModel):
    repo_key: str
    display_name: str
    project_path: str | None
    gitlab_project_id: int | None
    target_branch: str
    node_selector: str
    repo_role: RepoRole
    workspace_kind: str
    baseline: str | None
    bot_user_id: int | None
    delivery_token_id: int | None
    observer_bot_id: int | None
    observer_token_id: int | None
    bot_binding_state: BotBindingState


class AdminProjectSummary(BaseModel):
    project_id: str
    org_id: str
    name: str
    source_kind: ProjectSourceKind
    managed_via_web: bool
    deletable: bool
    onboarding_status: ProjectOnboardingStatus
    readiness_status: str
    config_version: int
    policy_version: str
    repo_topology: RepoTopology
    repo_count: int
    remote_origin_redacted: str | None
    transport_policy: GitTransportPolicy
    preview_mode: PreviewMode
    default_delivery_mode: Literal["SIMULATION"]
    real_delivery_allowed: bool
    bots_configured: bool
    last_verify_status: LastVerifyStatus
    last_verify_at: str | None
    updated_at: str
    updated_by: str | None


class AdmissionView(BaseModel):
    read_allowed: bool = True
    preview: bool = False
    report: bool = True


class AdminProjectDetail(AdminProjectSummary):
    operation_id: str | None = None
    read_only: bool
    repos: list[AdminRepoConfigView]
    member_bindings: list[MemberBindingView]
    command_profile: AdminCommandProfileInput | None
    admission_flags: AdmissionView
    ca_bundle_configured: bool
    last_step1_report: Step1VerifyReport | None


class AvailableNode(BaseModel):
    node_id: str
    os_family: str | None
    status: str
    supported_projects: list[str] | None


class AvailableMember(BaseModel):
    actor_id: str
    name: str
    dept: str
    eligible_roles: list[Role]


class AdminProjects(BaseModel):
    actor: User
    can_manage: bool
    available_nodes: list[AvailableNode]
    available_members: list[AvailableMember] | None = None
    allowed_intranet_http_origins: list[str] | None = None
    items: list[AdminProjectSummary]


class ProtectedBranch(BaseModel):
    name: str
    allow_force_push: bool
    bot_can_push: bool
    compliant: bool


class ReviewedFile(BaseModel):
    path: str
    found: bool
    sha256: str | None
    size_bytes: int | None
    ref_commit: str | None


class Inspection(BaseModel):
    inspected_at: str
    remote_writes: Literal[0]
    protected_branches: list[ProtectedBranch]
    reviewed_files: list[ReviewedFile]


def summary(row, installed):
    from ..workspace import registry
    from .control import as_utc

    meta = row.onboarding or {}
    demo = row.id == "mall-core"
    source = "BUILTIN_DEMO" if demo else "WEB_MANAGED" if meta else "CLI_MANAGED"
    status = meta.get("onboarding_status", "ACTIVE_SIMULATION" if row.readiness_status == "READY"
                      else "DISABLED")
    repos = row.repositories
    origin = next((r.remote_origin for r in repos.values()), None)
    return dict(
        project_id=row.id, org_id=row.org_id, name=row.name, source_kind=source,
        managed_via_web=bool(meta), deletable=not demo and status != "REVOKED",
        onboarding_status=status, readiness_status=row.readiness_status,
        config_version=row.config_version, policy_version=row.policy_version,
        repo_count=len(repos), remote_origin_redacted=origin,
        default_delivery_mode="SIMULATION",
        real_delivery_allowed=(row.admission or {}).get("real_delivery_allowed") is True,
        bots_configured=installed is not None and status != "REVOKED",
        last_verify_status=meta.get("last_verify_status", "UNVERIFIED"),
        last_verify_at=meta.get("last_verify_at"),
        updated_at=meta.get("updated_at") or as_utc(row.policy_updated_at).isoformat(),
        updated_by=meta.get("updated_by", row.policy_updated_by), **registry.settings(row),
    )


def detail(row, installed, can_manage, key=None):
    from ..infra.gitlab_transition import BINDING_IDS

    result = summary(row, installed)
    meta = row.onboarding or {}
    admission = row.admission or {}
    repos = []
    installed_rows = {r["repo_key"]: r for r in (installed or {}).get("repos", [])}
    for name, repo in row.repositories.items():
        ids = installed_rows.get(name, meta.get("bindings", {}).get(name, {}))
        configured = result["bots_configured"] and name in installed_rows
        repos.append(dict(
            repo_key=name, display_name=repo.display_name, project_path=repo.project_path,
            gitlab_project_id=repo.gitlab_project_id, target_branch=repo.default_target_branch,
            node_selector=repo.node_selector, repo_role=repo.repo_role,
            workspace_kind=repo.workspace_kind, baseline=repo.baseline,
            bot_binding_state=dict(delivery_configured=configured, observer_configured=configured,
                                   last_rotated_at=meta.get("rotated", {}).get(name)),
            **{field: ids.get(field) for field in BINDING_IDS},
        ))
    members = meta.get("member_bindings")
    if members is None:
        members = [dict(
            actor_id=actor, gitlab_user_id=number, project_role="DEVELOPER",
            rights={action + "_repos": admission.get(action, {}).get(actor, [])
                    for action in ("write", "deliver", "accept")},
        ) for actor, number in (installed or {}).get("users", {}).items()]
    profile = admission.get("command_profile")
    if profile:
        profile = {k: v for k, v in profile.items() if k != "cases"}
        profile.setdefault("config_source", "CONTROL_PLANE_ALLOWLIST")
    return AdminProjectDetail(
        **result, operation_id=key, repos=repos, member_bindings=members,
        read_only=not can_manage or not result["deletable"], command_profile=profile,
        admission_flags={k: admission[k] for k in AdmissionFlags.model_fields if k in admission},
        ca_bundle_configured=bool(installed and
                                  (installed.get("ca_bundle") or installed.get("ca_bundle_pem"))),
        last_step1_report=meta.get("last_step1_report"),
    ).model_dump(mode="json")
