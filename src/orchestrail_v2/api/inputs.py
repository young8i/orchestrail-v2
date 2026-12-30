"""Wave 1 wire types. Reject unrecognised fields including ownership and carry-over."""

from typing import Annotated, Literal
from ..ai import wire as ai
from ..node.wire import BrowserProfilePolicy, BrowserRunnerMode
from decimal import Decimal
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    AwareDatetime,
    model_validator,
    StrictBool,
    StringConstraints,
)

Text = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=10000, pattern=r"^[^\x00]+$"),
]
Id = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\x00]+$"),
]
Version = Annotated[int, Field(strict=True, ge=1, le=2147483647)]
Mode = Literal["SIMULATION", "REAL"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Input):
    system: Id
    space: Id
    kind: Id
    external_id: Id


class AC(Input):
    id: Id
    title: Text
    expected: Text


class DraftFields(Input):
    target_repo_keys: list[Id] | None = None
    task_type: Id | None = None
    primary_source: Source | None = None
    extra_sources: list[Source] = []
    split_from_task_id: Id | None = None
    split_reason: Text | None = None


class BrowserOptions(Input):
    browser_runner: BrowserRunnerMode | None = None
    browser_profile_policy: BrowserProfilePolicy | None = None


class Create(DraftFields, BrowserOptions):
    project_id: Id
    title: Text = Field(max_length=256)
    goal: str = Field(max_length=10000, pattern=r"^[^\x00]*$")
    acceptance_criteria: list[AC] = []


class Expected(Input):
    expected_state_version: Version


class Patch(DraftFields, Expected, BrowserOptions):
    title: Text | None = Field(None, max_length=256)
    goal: Text | None = None
    acceptance_criteria: list[AC] | None = None


class NextDraft(Input):
    goal: Text
    acceptance_criteria: list[AC]
    change_reason: Text | None = None
    expected_state_version: Version | None = None


class Submit(NextDraft, BrowserOptions):
    target_repo_keys: list[Id] | None = None
    expected_state_version: Version
    mode: Literal["SUBMIT_INITIAL", "SWITCH_NEW_REVISION"]
    delivery_mode: Mode

    @model_validator(mode="before")
    @classmethod
    def default_mode(cls, data):
        # Keep the existing explicit wire contract. Older clients omitting
        # the selection can only request the zero-write mode.
        if isinstance(data, dict) and "delivery_mode" not in data:
            return dict(data, delivery_mode="SIMULATION")
        return data


class TodoExpected(Expected):
    expected_todo_version: Version


class Changed(Input):
    id: Id
    steps: list[Text] = Field(min_length=1)


class Case(Changed):
    ac_id: Id
    title: Text
    expected_result: Text


class Edit(TodoExpected):
    testcases: list[Case] = Field(min_length=1)
    plan: Text | None = None


class Supplement(Expected):
    changed_testcases: list[Changed] = Field(min_length=1)
    reason: Text


class Binding(Input):
    plan_version_id: Id
    testcase_digest: Text
    confirmed_repos: list[Id] = Field(min_length=1)
    repo_baselines: dict[Id, Text]


class ImpactBinding(Input):
    repo_key: Id | None = None
    recheck_permission: StrictBool = False
    sync_strategy: Literal["CONFIRM_ADJUSTMENT", "REPLAN"] | None = None
    selected_option_id: Id | None = None
    confirmed_extra_tests: list[Id] = []


class DeliveryBinding(Input):
    preflight_id: Id
    binding_hash: Text


class Legacy(Input):
    repo_key: Id
    mr_ref: Id


class LegacyPlan(Input):
    acknowledged_legacy_mrs: list[Legacy]
    followup_plan: Text


class Scenario(Input):
    id: Id
    ac_id: Id
    title: Text
    steps: list[Text] = Field(min_length=1)
    expected_result: Text


class Rejection(Input):
    failed_ac_ids: list[Id] = Field(min_length=1)
    repro_steps: Text
    expected_behavior: Text
    actual_behavior: Text
    updated_testcases: list[Scenario] = Field(min_length=1)


class AcceptanceNote(Input):
    acceptance_note: Text | None = None


class Resolve(TodoExpected):
    action: Literal[
        "CONFIRM",
        "REJECT_REPLAN",
        "CANCEL",
        "REJECT",
        "CONFIRM_ADJUSTMENT",
        "REPLAN",
        "SELECT_OPTION",
        "CONFIRM_NOOP_CLOSE",
        "RETURN_CLARIFY",
        "PAUSE_TASK",
        "CONFIRM_SIMULATION",
        "CONFIRM_REAL_DELIVERY",
        "ACCEPT_PASS",
        "REJECT_RETURN",
        "ABANDON_ACCEPTANCE",
        "RETURN_TO_FIX",
        "CANCEL_DELIVERY",
    ]
    reason: Text | None = None
    payload: (
        Binding | ImpactBinding | DeliveryBinding | Rejection | AcceptanceNote | LegacyPlan | None
    ) = None


class Toggle(Input):
    key: Id
    enabled: StrictBool


class Policy(Input):
    optional_checks: list[Toggle]
    change_reason: Text = Field(max_length=128)


class Halt(Input):
    scope_type: Literal["PROJECT", "GLOBAL"]
    scope_id: Id
    active: StrictBool
    reason: Text = Field(max_length=128)


class Budget(Input):
    task_id: Id
    revision_id: Id
    extra_amount_limit: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    expires_at: AwareDatetime
    reason: Text


class Duplicate(BaseModel):
    task_id: str
    project_id: str
    title: str
    owner_name: str
    stage_label: str


class Saved(BaseModel):
    task_id: str
    state_version: int


class DraftResult(Saved):
    target_repo_keys: list[Id] | None = None
    revision_id: str
    status: Literal["DRAFT", "ADMISSION_BLOCKED"]
    missing_admission_items: list[str]


class Started(Saved):
    target_repo_keys: list[Id] | None = None
    revision_id: str
    run_id: str
    pinned_policy_release_id: str
    workflow_release_id: str
    operation_id: str


class Edited(Saved):
    decision_id: str
    plan_version_id: str
    todo_version: int
    testcase_digest: str


class Resolved(BaseModel):
    delivery_id: str | None = None
    approved_at: AwareDatetime | None = None
    expires_at: AwareDatetime | None = None
    decision_id: str
    resolution_id: str
    status: Literal["ACCEPTED", "APPLIED"]
    state_version: int
    operation_id: str


class Governed(BaseModel):
    operation_id: str
    updated: bool
    policy_version: str | None = None


class Plan(ai.UsageView):
    role_profile: Literal["PLANNER"] | None = None
    plan_version_id: str
    plan_no: int
    run_id: str
    plan: str
    testcases: list[Case]
    testcase_digest: str
    confirmed_repos: list[str]
    repo_baselines: dict[str, str]
    changed_ids: list[str]
    reason: str | None
    status: str
    rejection_reason: str | None = None
