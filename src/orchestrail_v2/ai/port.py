import json
import os
import re
from dataclasses import dataclass
from typing import Literal, Protocol
from pydantic import BaseModel, ConfigDict, Field
from .redaction import clean

PLANNER = "PLANNER"
CODER = "CODER"
REVIEW = "INDEPENDENT_REVIEWER"
MODES = ("deterministic", "cli_agent", "openai_compat")
UNAVAILABLE = "AI_PROVIDER_UNAVAILABLE"
INVALID = "AI_OUTPUT_SCHEMA_INVALID"
RATE = "AI_PROVIDER_RATE_LIMITED"
FENCE = "AI_FENCE_REJECTED"
SOFT = "SOFT_BUDGET_APPROVAL_REQUIRED"
HARD = "AI_BUDGET_HARD_LIMIT_EXCEEDED"


class Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
        str_min_length=1,
        str_max_length=10000,
    )


class Case(Strict):
    id: str
    ac_id: str
    title: str
    steps: list[str] = Field(min_length=1)
    expected_result: str


class Change(Strict):
    repo_key: str
    summary: str


class PlanOutput(Strict):
    plan_summary: str
    repo_changes: list[Change]
    testcases: list[Case]


class Patch(Strict):
    model_config = ConfigDict(str_strip_whitespace=False, str_max_length=65536)
    repo_key: str
    path: str
    operation: Literal["CREATE", "MODIFY", "DELETE"] = "MODIFY"
    content: str | None = Field(default=None, min_length=0)


class CodeChangeOutput(Strict):
    files: list[Patch]


class Issue(Strict):
    repo_key: str
    title: str
    detail: str


class Resolution(Strict):
    id: str
    status: Literal["UPHELD", "OVERTURNED"]


class ReviewOutput(Strict):
    verdict: Literal["PASS", "CHANGES_REQUESTED"]
    reviewed_commits_map: dict[str, str]
    covers_manual_changes: bool
    blocking_issues: list[Issue]
    advisory_notes: list[Issue]
    objection_resolutions: list[Resolution]


@dataclass(frozen=True)
class PlannerProfile:
    role = PLANNER
    timeout = 60
    schema = PlanOutput
    instruction = "Plan read-only. Cover every AC with unique test IDs. Include all repos."


class CoderProfile:
    role = CODER
    timeout = 120
    schema = CodeChangeOutput
    instruction = (
        "Propose complete replacements at listed paths. Preserve unrelated edits. No commands. "
        "Only for REAL_GIT use operation CREATE, MODIFY or DELETE (null content) and safe "
        "relative paths within the requested repositories. Never modify a truncated file."
    )


class ReviewerProfile:
    role = REVIEW
    timeout = 90
    schema = ReviewOutput
    instruction = "Independent read-only review of all tested commits including manual edits. Resolve every objection."


class AIExecutorPort(Protocol):
    def execute_plan(self, context): ...
    def execute_coding(self, context): ...
    def execute_review(self, context): ...


def env(key, default=""):
    return os.getenv("ORCHESTRAIL_AI_" + key, default)


def config(profile):
    from .drivers.engineer import MODEL

    role = profile.role.removeprefix("INDEPENDENT_")
    driver = env(role + "_EXECUTOR", env("EXECUTOR", "deterministic"))
    model = "deterministic-v1" if driver == "deterministic" else env(role + "_MODEL", env("MODEL"))
    if driver == "cli_agent" and model == MODEL:
        return driver, model
    if (
        (model == "deterministic-v1" and driver != "deterministic")
        or not re.fullmatch(r"[\w.-]{1,128}", model)
        or clean(model) != model
    ):
        model = ""
    return driver, model


def mode():
    modes = {config(p)[0] for p in (PlannerProfile, CoderProfile, ReviewerProfile)}
    return next(iter(modes)) if len(modes) == 1 and modes <= set(MODES) else "hybrid"


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from strings(item)


def validate(profile, c, raw, *, diagnostics=None):
    if diagnostics is not None:
        diagnostics.update(schema_valid=False, business_valid=False, failure="SCHEMA_MISMATCH")
    result = profile.schema.model_validate(raw).model_dump()
    if diagnostics is not None:
        diagnostics.update(schema_valid=True, failure="BUSINESS_VALIDATION")
    if clean(result) != result or any("\x00" in s for s in strings(result)):
        raise ValueError
    if any(re.search(r"(?im)^(?:diff --git |@@ -|-----BEGIN )", s) for s in strings(result)):
        raise ValueError
    if profile.role == PLANNER:
        from ..api.inputs import Case as WireCase

        cases = [WireCase.model_validate(a) for a in result["testcases"]]
        if (
            not cases
            or len({a.id for a in cases}) != len(cases)
            or {a.ac_id for a in cases} != {a["id"] for a in c["criteria"]}
            or len(result["repo_changes"]) != len(c["repos"])
            or {i["repo_key"] for i in result["repo_changes"]} != set(c["repos"])
        ):
            raise ValueError
    elif profile.role == CODER:
        seen = set()
        for f in result["files"]:
            k = f["repo_key"]
            if c.get("workspace_kind") == "REAL_GIT":
                from ..workspace.changes import name, text

                item = (k, name(f["path"]).casefold())
                if (k not in c["files"] or item in seen or
                        (f["operation"] == "DELETE") != (f["content"] is None)):
                    raise ValueError
                if f["content"] is not None:
                    text(f["content"])
                if any(a["path"] == f["path"] and a["truncated"]
                       for a in c["files"][k].get("entries", [])):
                    raise ValueError
                seen.add(item)
                continue
            if (
                k in seen or f.pop("operation") != "MODIFY" or not f["content"]
                or k not in c["files"]
                or f["path"] != c["files"][k]["path"]
                or "\0" in f["content"]
            ):
                raise ValueError
            seen.add(k)
            if k == "order-api":
                if not isinstance(json.loads(f["content"]), dict):
                    raise ValueError
            elif re.search(
                r"(?i)<\s*(?:script|iframe|object|link|embed|base|style|svg)|\bon\w+\s*=|(?:src|href|action)\s*=|url\s*\(|http-equiv",
                f["content"],
            ):
                raise ValueError
    else:
        tested = c["report"]["tested_commits_map"]
        resolutions = result["objection_resolutions"]
        if (
            tested != result["reviewed_commits_map"]
            or not result["covers_manual_changes"]
            or set(tested) != set(c["diffs"])
            or not set(c["manual"]) <= set(tested)
            or any(not c["diffs"][k].strip() for k in c["manual"])
            or sorted(i["id"] for i in resolutions) != sorted(i["id"] for i in c["objections"])
            or any(
                i["repo_key"] not in tested
                for i in result["blocking_issues"] + result["advisory_notes"]
            )
            or (
                result["verdict"] == "PASS"
                and (result["blocking_issues"] or any(i["status"] == "UPHELD" for i in resolutions))
            )
        ):
            raise ValueError
    if diagnostics is not None:
        diagnostics.update(business_valid=True, failure="NONE")
    return result
