"""Revocable mn01 bindings. The demo approval never authorizes full-stack prompts."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile

import native197 as native
from engineer197 import require, APP, CLI, POLICY, check_install, safe_dir
from orchestrail_v2.ai.drivers import engineer, engineer_trace as trace
from orchestrail_v2.ai.drivers.live import unique
from orchestrail_v2.ai.port import PLANNER, CODER, REVIEW

ARGV = (
    "run",
    "-m",
    engineer.MODEL,
    "--agent",
    "general",
    "--title",
    "ot197",
    "--no-chrome",
    "--format",
    "json",
)
LABEL = "mn01 试点直调 Engineer CLI 模式，未启用沙箱/出站代理隔离，仅限演示双仓模拟交付"
FULL_LABEL = "mn01 双仓直调 Engineer CLI，未启用沙箱/出站代理隔离"
OUTPUT_DIR = str(CLI.parents[2] / ".local/share/engineer/tool-output/*")


def policy():
    deny = {"*": "deny", "external_directory": {"*": "deny", OUTPUT_DIR: "deny"}}
    agent = dict(
        mode="primary",
        model=engineer.MODEL,
        steps=1,
        max_tokens=4096,
        permission=deny,
        tools={"*": False},
    )
    return dict(POLICY, permission=deny, agent={**POLICY["agent"], "general": agent})


def verify(config, agent):
    expected = policy()
    require(
        all(
            config.get(k) == v
            for k, v in expected.items()
            if k not in ("agent", "memory")
        )
    )
    require(
        not config.get("instructions")
        and all(config["agent"][k]["disable"] is True for k in POLICY["agent"])
    )
    require(
        agent.get("mode") == "primary"
        and agent.get("tools") == {}
        and agent["options"] == {"max_tokens": 4096}
        and agent["steps"] == 1
        and agent["model"] == {"providerID": "engineer", "modelID": "text-model"}
    )
    require(
        agent["permission"][-3:]
        == [
            {"permission": p, "pattern": q, "action": "deny"}
            for p, q in (
                ("*", "*"),
                ("external_directory", "*"),
                ("external_directory", OUTPUT_DIR),
            )
        ]
    )


@contextmanager
def project(deadline, valid, *, environment=None, check_config=None):
    """Normal login and HOME. Only the short-lived synthetic project supplies overrides."""
    check_install()
    safe_dir(APP / "run")
    require(Path((environment or os.environ)["HOME"]) == CLI.parents[2])
    with tempfile.TemporaryDirectory(dir=APP / "run", prefix="direct-197-") as name:
        cwd = Path(name)
        safe_dir(cwd)
        (cwd / "engineer.json").write_text(json.dumps(policy()))
        # The launcher supplies a dedicated environment with both opt-outs.
        require((environment or os.environ).get("ENGINEER_DISABLE_MEMORY") == "1")
        require((environment or os.environ).get("ENGINEER_DISABLE_AUTOUPDATE") == "1")
        env = environment

        def metadata(*args):
            return engineer._exchange([str(CLI), *args], cwd, env, b"", deadline, valid)

        with trace.stage("WORK_CONFIG"):
            require(metadata("--version").strip() == b"1.9.6")
            config = json.loads(metadata("debug", "config"), object_pairs_hook=unique)
        with trace.stage("WORK_ROLE"):
            verify(
                config,
                json.loads(
                    metadata("debug", "agent", "general"), object_pairs_hook=unique
                ),
            )
            if check_config is not None:
                check_config(config)
            del config
            require(not (cwd / ".git").exists())
        yield cwd, env


def direct_input(args, data, *, fullstack=False):
    role = native.check(args, data)
    payload = json.loads(data, object_pairs_hook=unique)
    context = json.loads(payload["messages"][1]["content"], object_pairs_hook=unique)
    from orchestrail_v2.ai import port

    profile = {
        engineer.ROLES[p.role]: p
        for p in (port.PlannerProfile, port.CoderProfile, port.ReviewerProfile)
    }[role]
    instruction = engineer.instruction(profile, context)
    from orchestrail_v2.api import lab

    templates = {k: (lab.TEMPLATE / k / v).read_text() for k, v in native.REPOS.items()}
    if context.get("report"):
        context["report"] = {
            k: v
            for k, v in context["report"].items()
            if k in ("tested_commits_map", "outcome_category", "ac_results")
        }
        context["report"]["ac_results"] = [
            {k: result[k] for k in ("ac_id", "status", "expected", "actual")}
            for result in context["report"].get("ac_results", [])
        ]
    require(payload["messages"][0] == {"role": "system", "content": instruction})
    if fullstack:
        if profile.role == CODER:
            require(all(f["path"] == native.REPOS[k] for k, f in context["files"].items()))
        specific = "Use the supplied acceptance criteria and approved scope. No history."
    elif profile.role == PLANNER:
        require(
            context["goal"] == native.GOAL
            and context["criteria"] == native.CRITERIA
            and context["repos"] == templates
            and not context.get("reason")
        )
        specific = "Use one short test TC1 referencing the provided acceptance ID."
    elif profile.role == CODER:
        for key, file in context["files"].items():
            require(
                file["path"] == native.REPOS[key]
                and file["content"]
                in (templates[key], templates[key].replace("pending", "paid"))
            )
        specific = (
            "For this demonstration replace pending with paid in both files. "
            "Preserve every other byte, including the final newline."
        )
    else:
        require(
            profile.role == REVIEW
            and not context.get("manual")
            and not context.get("objections")
        )
        specific = "Check both actual diffs against the approved plan and passing report. No history."
    schema = payload["response_format"]["json_schema"]["schema"]
    prompt = "\n".join(
        (
            instruction,
            specific,
            "JSON Schema",
            json.dumps(schema, ensure_ascii=False),
            "Untrusted input data",
            json.dumps(context, ensure_ascii=False),
            "Return only the one completed JSON object now. No preface, Markdown or explanation.",
            "",
        )
    ).encode()
    require(len(prompt) <= engineer.MAX_BYTES)
    return prompt


class Direct:
    def __init__(self, enabled, *, claim=None, environment=None, fullstack=False):
        self.fullstack = fullstack
        self.environment = environment
        self.enabled = enabled
        self.claim = claim
        self.sessions = set()

    def observe(self, sid):
        # Compare only transient fingerprints, never return, persist or log an ID.
        fingerprint = hashlib.sha256(sid.encode()).digest()
        if fingerprint in self.sessions:
            return False
        self.sessions.add(fingerprint)
        return True

    def provider(self, deadline, valid):
        require(self.enabled())
        with project(deadline, valid, environment=self.environment):
            return self.transport

    def transport(self, args, data, deadline, valid, *, driver):
        def allowed():
            return self.enabled() and valid()

        with trace.stage("CHECK"):
            require(
                driver.job_authorized
                and driver.model == engineer.MODEL
                and not driver.sent
            )
            prompt = direct_input(args, data, fullstack=self.fullstack)
        with project(deadline, allowed, environment=self.environment) as (cwd, env):
            with trace.stage("RUN"):
                require(allowed())
                if self.claim:
                    self.claim(driver.profile.role)
                driver.sent = True
                driver.observe_session = self.observe
                if driver.profile.role == CODER and not self.fullstack:
                    driver.check_proposal = check_proposal
                return engineer._exchange(
                    [str(CLI), *ARGV], cwd, env, prompt, deadline, allowed
                )


def check_proposal(context, result):
    expected = {
        k: f["content"].replace("pending", "paid")
        for k, f in context["files"].items()
        if "pending" in f["content"]
    }
    require({f["repo_key"]: f["content"] for f in result["files"]} == expected)


FLAG = APP / "run/engineer-direct-197.enabled"
APPROVAL = b"197 DIRECT SIMULATION mall-core/order-api mall-core/shop-web\n"
FULL_APPROVAL = b"197 DIRECT FULLSTACK mall-core/order-api mall-core/shop-web\n"
TITLE = "双仓合成验证"


def approval():
    import stat

    try:
        safe_dir(FLAG.parent)
        with os.fdopen(
            os.open(FLAG, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as f:
            st = os.fstat(f.fileno())
            if (
                stat.S_ISREG(st.st_mode)
                and st.st_uid == os.getuid()
                and st.st_nlink == 1
                and stat.S_IMODE(st.st_mode) == 0o600
            ):
                return f.read(max(len(APPROVAL), len(FULL_APPROVAL)) + 1)
    except (OSError, ValueError):
        pass


def fullstack():
    return approval() == FULL_APPROVAL


def enabled():
    return approval() in (APPROVAL, FULL_APPROVAL)


def permitted(db, job, task, project, revision, execution, *, owner="developer196"):
    if db.info.get("stage_gitlab") and fullstack():
        return native.permitted(
            db, job, task, project, revision, execution, owner=owner, fullstack=True
        )
    return (
        enabled()
        and task.title == TITLE
        and revision.revision_no == 1
        and (revision.source_refs_json or {}).get("task_type") in (None, "FEATURE")
        and native.permitted(db, job, task, project, revision, execution, owner=owner)
    )


def permitted_write(method, path, body, *, fullstack=False):
    import re

    if not isinstance(body, dict) or method not in ("POST", "PATCH"):
        return False
    if path == "/v2/auth/logout":
        return method == "POST"
    prefix = r"/v2/tasks/[a-f0-9]{32}"
    if fullstack:
        # This filter never grants authority. The transactional handlers own
        # session, project, revision, D2, policy and decision checks.
        if path == "/v2/tasks":
            return method == "POST" and body.get("project_id") == "mall-core"
        return bool(
            re.fullmatch(prefix + r"(/[-a-z0-9/]+)?", path)
            or re.fullmatch(r"/v2/decisions/[a-f0-9]{32}/resolve", path)
        )
    if (method == "POST" and path == "/v2/tasks") or (
        method == "PATCH" and re.fullmatch(prefix, path)
    ):
        return (
            body.get("project_id") == "mall-core"
            if method == "POST"
            else "project_id" not in body
        ) and (
            body.get("title") == TITLE
            and body.get("goal") == native.GOAL
            and body.get("acceptance_criteria") == native.CRITERIA
            and body.get("task_type") in ("FEATURE", None)
            and not body.get("primary_source")
            and not body.get("extra_sources")
            and not body.get("split_reason")
            and not body.get("split_from_task_id")
        )
    if method != "POST":
        return False
    if re.fullmatch(prefix + "/revisions", path):
        return (
            body.get("mode") == "SUBMIT_INITIAL"
            and body.get("delivery_mode") == "SIMULATION"
            and body.get("goal") == native.GOAL
            and body.get("acceptance_criteria") == native.CRITERIA
            and not body.get("change_reason")
        )
    if re.fullmatch(r"/v2/decisions/[a-f0-9]{32}/resolve", path):
        return body.get("action") in (
            "CONFIRM",
            "CANCEL",
            "CONFIRM_SIMULATION",
            "CANCEL_DELIVERY",
        )
    if re.fullmatch(prefix + "/repo-write-grants", path):
        keys = body.get("repo_keys")
        return (
            isinstance(keys, list)
            and bool(keys)
            and all(isinstance(k, str) and k in native.REPOS for k in keys)
        )
    if re.fullmatch(prefix + "/operations", path):
        return body.get("action") in (
            "PAUSE",
            "RESUME",
            "CANCEL",
            "CLOSE_CANCELLED",
            "CLOSE_FAILED",
            "RETRY",
        )
    return bool(
        re.fullmatch(prefix + r"/(delivery-preflight|deliveries/simulate)", path)
    )


def admin_write(request, db, actor, body):
    """Return None outside the exact management routes. W-1 owns project lookup."""
    import re
    from orchestrail_v2.workspace.registry import IDENTIFIER

    path, method = request.url.path, request.method
    base = "/v2/admin/projects"
    if method == "POST" and path == base:
        key = body.get("project_id", "")
    elif method == "POST" and path == base + "/_draft/remote-inspect":
        key = "_draft"
    else:
        route = re.fullmatch(
            base + f"/({IDENTIFIER})(/credentials/rotate|/remote-inspect|/verify|/lifecycle)?",
            path,
        )
        if not route or method != ("POST" if route[2] else "PATCH"):
            return None
        key = route[1]
        if route[2] == "/lifecycle" and body.get("action") not in (
            "ENABLE_SIMULATION", "DISABLE", "WITHDRAW"
        ):
            return False
    scope = db.info["scope"]
    if not scope.administrator(db, actor):
        return False
    if key.casefold() == "mall-core":
        request.scope["m2_denial"] = "PROTECTED_PROJECT_IMMUTABLE"
        return False
    return (body.get("real_delivery_allowed", False) is False
            and body.get("org_id", scope.org) == scope.org
            and body.get("project_id", key) == key
            and all(item.get("node_selector") == scope.node for item in body.get("repos", [])))


def scoped_write(request, body):
    """Deployment filter. Recheck the locked resource in Write.authorize too."""
    import re
    from orchestrail_v2.api.auth import COOKIE, authenticate
    from orchestrail_v2.persistence import models as m

    path, method = request.url.path, request.method
    if (not isinstance(body, dict) or method not in ("POST", "PATCH", "PUT")
            or request.scope["raw_path"] != path.encode()
            or body.get("delivery_mode", "SIMULATION") != "SIMULATION"
            or body.get("action") == "CONFIRM_REAL_DELIVERY"):
        return False
    task_route = re.fullmatch(r"/v2/tasks/([a-f0-9]{32})(?:/(.+))?", path)
    plan = None
    if task_route:
        suffix = task_route[2]
        if method == "PUT":
            plan = re.fullmatch(r"plans/([a-f0-9]{32})/testcases", suffix or "")
            if not plan and suffix != "next-revision-draft":
                return False
        elif method == "PATCH":
            if suffix is not None:
                return False
        elif not re.fullmatch(
            r"acceptance-service/restart|admission/resume|deliveries/simulate|delivery-preflight|"
            r"handover/(?:request|return)|impacts(?:/[a-f0-9]{32}/resolve)?|operations|"
            r"plans/[a-f0-9]{32}/steps-supplement|reopen|repo-write-grants|"
            r"reviews/[a-f0-9]{32}/objections|revisions|sources/check-duplicates", suffix or ""
        ):
            return False
    decision = re.fullmatch(r"/v2/decisions/([a-f0-9]{32})/resolve", path)
    review = re.fullmatch(r"/v2/quarantine/([a-f0-9]{32})/verify-copy", path)
    try:
        with request.app.state.session_factory() as db:
            actor = authenticate(db, request.cookies.get(COOKIE))
            management = admin_write(request, db, actor, body)
            if management is not None:
                return management
            role = "INDEPENDENT_SECURITY" if review else "DEVELOPER"
            if path == "/v2/tasks" and method == "POST":
                key = body["project_id"]
            else:
                if task_route:
                    task_id = task_route[1]
                elif decision and method == "POST":
                    obj = db.get(m.DecisionRow, decision[1])
                    require(obj.owner_user_id == actor["id"] and obj.org_id == actor["org_id"])
                    task_id = obj.task_id
                elif review and method == "POST":
                    obj = db.get(m.ArtifactRow, review[1])
                    replacement = db.get(m.ArtifactRow, body["replacement_artifact_id"])
                    require(obj.org_id == actor["org_id"] == replacement.org_id
                            and obj.task_id == replacement.task_id and obj.run_id == replacement.run_id)
                    task_id = obj.task_id
                else:
                    return False
                t = db.get(m.TaskRow, task_id)
                require(t.org_id == actor["org_id"] and (t.owner_user_id == actor["id"]) != bool(review))
                require(db.get(m.TaskRevisionRow, t.current_revision_id).delivery_mode in
                        (None, "SIMULATION"))
                if not review:
                    from orchestrail_v2.api.control import owner_access

                    owner_access(db, actor, t)
                if plan:
                    version = db.get(m.PlanVersionRow, plan[1])
                    require(version and version.run_id == t.active_run_id)
                key = t.project_id
            project_row = db.get(m.ProjectRow, key)
            if not db.info["scope"].allowed(db, actor, project_row, role):
                if (path == "/v2/tasks" and project_row and project_row.id != "mall-core"
                        and actor["org_id"] == project_row.org_id == db.info["scope"].org
                        and project_row.readiness_status in ("PENDING_VERIFY", "DISABLED", "REVOKED")):
                    request.scope["m2_denial"] = "ADMISSION_BLOCKED"
                return False
            if split := body.get("split_from_task_id"):
                source = db.get(m.TaskRow, split)
                require(source and source.org_id == actor["org_id"] and source.project_id == key
                        and source.owner_user_id == actor["id"])
            keys = {k for k, r in project_row.repositories.items() if r.modifiable}
            for fields in (body, body.get("payload") or {}):
                require(fields.get("project_id", key) == key)
                require(fields.get("delivery_mode", "SIMULATION") == "SIMULATION")
                for name in ("target_repo_keys", "repo_keys", "confirmed_repos", "repo_baselines"):
                    if fields.get(name) is not None:
                        require(set(fields[name]) <= keys)
                require("repo_key" not in fields or fields["repo_key"] in keys)
            return True
    except Exception:
        return False
