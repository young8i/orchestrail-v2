"""Revocable per-run simulation grant. The CLI can propose changes only."""

from decimal import Decimal
import hashlib
import json
import re
import time

import engineer197
from injection import directory, private_bytes, require
from m1_files import write, sync
import native197
from orchestrail_v2.ai import ledger, port
from orchestrail_v2.ai.drivers import engineer
from orchestrail_v2.ai.drivers.live import unique
from orchestrail_v2.ai.redaction import clean, contains_credentials
from orchestrail_v2.api.control import fingerprint, owner_access
from orchestrail_v2.persistence import models as m
from orchestrail_v2.workspace import planning, registry, staging

PHASES = {
    "PLANNING": (port.PLANNER, "PLAN"),
    "DEVELOP": (port.CODER, "DEV"),
    "FIX": (port.CODER, "DEV"),
    "REVIEW": (port.REVIEW, "REVIEW"),
}


def identity(root, org, owner):
    # No access to the demo login or personal CLI state. The wrapper only checks
    # metadata. The executable receives isolated read-only access to one file.
    from orchestrail_v2.workspace.platform import check_private

    base = directory(root / "model-m2")
    tenant = directory(base / registry.identifier(org))
    profile = directory(tenant / registry.identifier(owner))
    auth = directory(directory(profile / "data") / "engineer") / "auth.json"
    check_private(auth)
    info = auth.lstat()
    return profile, fingerprint(
        [info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size]
    )


def scope(task, project, run, revision, user):
    return dict(
        task=task.id,
        project=project.id,
        org=project.org_id,
        owner=task.owner_user_id,
        principal=fingerprint(
            [user.id, user.org_id, user.oidc_issuer, user.oidc_subject]
        ),
        revision=revision.id,
        run=run.id,
        node=run.node_id,
        namespace=run.temporal_namespace,
        repositories=sorted(project.repositories),
        policy=project.policy_version,
        binding=registry.binding(project),
        request=fingerprint(
            [
                revision.goal,
                revision.acceptance_criteria_json,
                revision.source_refs_json,
            ]
        ),
    )


def authorize(root, db, ask, *, revoke=False):
    folder = directory(root / "run") / "engineer-grants"
    run_id = ask("运行 ID ")
    require(re.fullmatch("[0-9a-f]{32}", run_id))
    path = folder / run_id
    if revoke:
        directory(folder)
        require(ask("撤销本次调用授权，输入 REVOKE ") == "REVOKE")
        path.unlink()
        sync(folder)
        return True
    run = db.get(m.TaskRunRow, run_id)
    task = db.get(m.TaskRow, run.task_id)
    project = db.get(m.ProjectRow, task.project_id)
    revision = db.get(m.TaskRevisionRow, run.revision_id)
    require(
        run.dispatch_mode == "TEMPORAL"
        and revision.delivery_mode == "SIMULATION"
        and task.active_run_id == run.id
        and task.org_id == project.org_id
        and task.current_revision_id == revision.id
        and project.id != "mall-core"
        and project.admission["real_delivery_allowed"] is False
    )
    owner_access(db, dict(id=task.owner_user_id, org_id=project.org_id), task)
    from injection import NAMESPACE
    from m2_registry import principals, verify_user

    row = principals(root / "private")[task.owner_user_id]
    user = verify_user(db, row)
    require(
        user
        and row["role"] == "DEVELOPER"
        and user.org_id == project.org_id
        and run.temporal_namespace == NAMESPACE
        and project.readiness_status == "READY"
        and {r.node_selector for r in project.repositories.values()} == {run.node_id}
    )
    grant = scope(task, project, run, revision, user)
    for field in ("task", "project", "org", "owner", "revision", "node", "policy"):
        require(ask("复核 " + field + " ") == grant[field])
    for key in grant["repositories"]:
        require(ask("核准下一仓键（按字典序） ") == key)
    stages = ask("阶段（PLAN DEV REVIEW，空格分隔） ").split()
    require(stages and set(stages) <= {"PLAN", "DEV", "REVIEW"})
    limit = Decimal(ask("本任务累计预算上限（美元） "))
    require(0 < limit <= Decimal(str(project.admission.get("hard_limit", 3))))
    seconds = int(ask("有效秒数（最多 86400） "))
    require(0 < seconds <= 86400)
    require(ask("确认核准资料、命令与独立 CLI，输入 SIMULATION ") == "SIMULATION")
    now = int(time.time())
    grant["login"] = identity(root, grant["org"], grant["owner"])[1]
    grant.update(issued=now, expires=now + seconds, stages=stages, budget=str(limit))
    folder.mkdir(mode=0o700, exist_ok=True)
    write(path, json.dumps(grant).encode())
    return True


def granted(root, db, task, project, run, revision, user, stage):
    grant_path = directory(root / "run") / "engineer-grants" / run.id
    grant = json.loads(private_bytes(grant_path), object_pairs_hook=unique)
    issued, until = grant.pop("issued"), grant.pop("expires")
    stages, limit = grant.pop("stages"), Decimal(grant.pop("budget"))
    require(
        type(issued) is int
        and type(until) is int
        and issued <= time.time() < until
        and until - issued <= 86400
        and isinstance(stages, list)
        and stage in stages
        and set(stages) <= {"PLAN", "DEV", "REVIEW"}
    )
    require(grant.pop("login") == identity(root, project.org_id, user.id)[1])
    require(grant == scope(task, project, run, revision, user))
    b = ledger.budget(db, task, project)
    require(
        not ledger.limit(b)
        and 0 < limit <= Decimal(b["hard_limit_usd"])
        and Decimal(b["spent_usd"]) + Decimal(b["projected_next_usd"]) <= limit
    )


def review_input(run, data, context):
    commits = data["commits"]
    report = data["reports"][-1]
    require(
        report["outcome_category"] == "PASS" and report["tested_commits_map"] == commits
    )
    require(context["report"] == report and context["manual"] == data["manual"])
    require(context["objections"] == data.get("objections", []))
    require(
        all(step["sanitization_status"] == "CLEAN" for step in report["command_steps"])
    )
    require(all(not ac["quarantined_count"] for ac in report["ac_results"]))
    from orchestrail_v2.api.ai_steps import review_diffs

    diffs = review_diffs(run, data)
    require(any(diffs.values()))
    require(context["diffs"] == diffs)


def proposal(context, output):
    require(output["files"])
    for patch in output["files"]:
        entries = context["files"][patch["repo_key"]]["entries"]
        entry = next((e for e in entries if e["path"] == patch["path"]), None)
        if patch["operation"] == "CREATE":
            require(entry is None and patch["content"])
        else:
            require(
                entry
                and not entry["truncated"]
                and entry["content"] != patch["content"]
            )


class Business:
    def __init__(self, root):
        self.root = root

    def permitted(self, db, job, task, project, revision, execution):
        try:
            return self._check(db, job, task, project, revision, execution)
        except Exception:
            return False

    def _check(self, db, job, task, project, revision, execution):
        from orchestrail_v2.api import engine
        from orchestrail_v2.api.auth import roles
        from orchestrail_v2.infra.gitlab_transition import named_actor

        runtime = db.info["scope"]
        run = db.get(m.TaskRunRow, job.run)
        require(
            runtime.role == "node" and runtime.matches(task, project, run, revision)
        )
        require(
            job.driver == "cli_agent"
            and job.model == engineer.MODEL
            and job.task == task.id
            and job.org == task.org_id
            and job.project == project.id
        )
        role, stage = PHASES[job.phase]
        require(job.profile.role == role)
        user = db.get(m.UserRow, task.owner_user_id)
        actor = dict(id=user.id, org_id=user.org_id)
        require(
            user.org_id == task.org_id
            and user.oidc_issuer
            and named_actor(user.oidc_subject)
            and named_actor(user.id)
            and roles(db, actor, project.id) == ["DEVELOPER"]
        )
        owner_access(db, actor, task)
        granted(self.root, db, task, project, run, revision, user, stage)
        context = job.context
        require(
            context["workspace_kind"] == registry.REAL
            and clean(context) == context
            and not contains_credentials(context)
        )
        keys = {k for k, r in project.repositories.items() if r.modifiable}
        if stage == "PLAN":
            require(
                not execution
                and job.command
                and context["goal"] == revision.goal
                and context["criteria"] == json.loads(revision.acceptance_criteria_json)
            )
            actual = planning.context(project, run, keys, task=task)
            require(all(context[k] == v for k, v in actual.items()))
        else:
            require(
                execution
                and execution.phase == job.phase
                and execution.run_id == run.id
            )
            data = execution.data
            plan = db.get(m.PlanVersionRow, run.approved_plan_id)
            require(
                context["phase"] == job.phase
                and context["report"]
                == (data["reports"][-1] if data["reports"] else None)
            )
            require(
                plan.run_id == run.id
                and context["plan"] == plan.snapshot["plan"]
                and context["testcases"] == plan.snapshot["testcases"]
            )
            require(set(data["keys"]) == set(plan.snapshot["confirmed_repos"]) <= keys)
            require(engine.writable(db, task, project, execution, data["keys"]))
            staging.verify(task, project, run, data["commits"])
            require(
                data["heads"] | data["integration_heads"]
                == run.workspace_snapshot["heads"]
            )
            if stage == "DEV":
                require(context["files"] == planning.code_context(run, data)["files"])
            else:
                review_input(run, data, context)
        return True

    def observe(self, driver, sid):
        require(isinstance(sid, str) and sid.isprintable() and sid.strip())
        # Exclusive creation also rejects replay after restart or in another worker.
        folder = directory(self.root / "run") / "engineer-sessions"
        folder.mkdir(mode=0o700, exist_ok=True)
        try:
            write(folder / hashlib.sha256(sid.encode()).hexdigest(), b"used")
        except FileExistsError:
            return False
        driver.fresh_session = True
        return True

    def provider(self, deadline, valid):
        require(engineer197.APP == self.root)
        return self.transport

    def transport(self, args, data, deadline, valid, *, driver):
        role = driver.profile.role
        payload = json.loads(data, object_pairs_hook=unique)
        require(
            driver.job_authorized and not driver.sent and driver.model == engineer.MODEL
        )
        require(engineer.invocation(payload, role) == (args, data))
        require(
            payload["max_tokens"] == 4096
            and payload["response_format"]["json_schema"]["strict"] is True
        )
        context = json.loads(
            payload["messages"][1]["content"], object_pairs_hook=unique
        )
        require(
            context == driver.job.context and context["workspace_kind"] == registry.REAL
        )
        require(
            payload["messages"][0]["content"]
            == engineer.instruction(driver.profile, context)
        )
        grant = json.loads(
            private_bytes(self.root / "run/engineer-grants" / driver.job.run),
            object_pairs_hook=unique,
        )
        profile, login = identity(self.root, driver.job.org, grant["owner"])
        require(grant["login"] == login and valid())
        with native197.fresh(
            engineer.ROLES[role], deadline, valid, business_identity=profile
        ) as (cmd, cwd, env, host):
            require(host is None and valid())
            if role == port.CODER:
                driver.check_proposal = proposal
            driver.observe_session = lambda sid: self.observe(driver, sid)
            driver.sent = True
            return engineer._exchange(
                [*cmd, *args, *engineer197.OPTIONS[1:]], cwd, env, data, deadline, valid
            )
