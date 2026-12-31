"""Revocable per-run simulation grant. The CLI can propose changes only."""

from contextlib import contextmanager
from decimal import Decimal
import hashlib
import json
import os
import re
import secrets
import stat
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


ISOLATED = "ISOLATED_HTTPS"
DIRECT = "MN01_DIRECT_214"
FLAG = "engineer-m2-direct.enabled"
DIRECT_ARGS = (
    "run",
    "-m",
    engineer.MODEL,
    "--agent",
    "general",
    "--title",
    "ot196",
    "--no-chrome",
    "--format",
    "json",
)


def local_login():
    """Metadata only. Only the signed-off CLI may read its login material."""
    from orchestrail_v2.workspace.platform import check_private

    account = engineer197.ACCOUNT
    path = account / ".local/share/engineer/auth.json"
    for folder in path.parents[:4]:
        info = folder.lstat()
        require(
            stat.S_ISDIR(info.st_mode)
            and folder.resolve() == folder
            and info.st_uid == os.getuid()
            and not info.st_mode & 0o022
        )
    check_private(path)
    info = path.lstat()
    require(info.st_size > 0)
    return [info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns]


def direct_scope(project, user):
    from m1_project import ORIGIN, PROJECT
    from orchestrail_v2.infra.gitlab_transition import named_actor

    (repo,) = project.repositories.values()
    require(
        project.id != "mall-core"
        and project.org_id == user.org_id
        and named_actor(user.id)
        and user.oidc_issuer
        and named_actor(user.oidc_subject)
        and project.readiness_status == "READY"
        and project.admission["real_delivery_allowed"] is False
        and project.admission["read_allowed"] is True
        and project.admission["transport_policy"] == registry.HTTP
        and project.admission["controlled_http_origin"] == repo.remote_origin == ORIGIN
        and repo.project_path == PROJECT
        and repo.modifiable
        and repo.workspace_kind == registry.REAL
    )
    return dict(
        decision="e1746",
        mode=DIRECT,
        delivery="SIMULATION",
        model=engineer.MODEL,
        org=user.org_id,
        owner=user.id,
        project=project.id,
        repository=repo.repo_key,
        node=repo.node_selector,
        policy=project.policy_version,
        binding=registry.binding(project),
        principal=fingerprint(
            [user.id, user.org_id, user.oidc_issuer, user.oidc_subject]
        ),
    )


def enable_direct(root, db, project_id, ask):
    from m2_registry import assigned

    project = db.get(m.ProjectRow, project_id)
    (uid,) = [uid for uid, role in assigned(db, project_id) if role == "DEVELOPER"]
    approval = direct_scope(project, db.get(m.UserRow, uid))
    for name in ("org", "owner", "repository", "node", "model"):
        require(ask("复核 " + name + " ") == approval[name])
    require(
        ask("已签核本人本机内置模型、无沙箱及内网明文风险，输入 e1746 SIMULATION ")
        == "e1746 SIMULATION"
    )
    require(engineer197.APP == root)
    engineer197.check_install()
    approval.update(login=local_login(), serial=secrets.token_hex(16))
    write(directory(root / "run") / FLAG, json.dumps(approval).encode())
    return True


def disable_direct(root, ask):
    require(ask("立即撤销本机直调，输入 REVOKE ") == "REVOKE")
    folder = directory(root / "run")
    (folder / FLAG).unlink()
    sync(folder)
    return True


def approval(root):
    path = directory(root / "run") / FLAG
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    data = json.loads(private_bytes(path), object_pairs_hook=unique)
    require(
        os.path.samestat(info, path.lstat())
        and set(data)
        == {
            "decision",
            "mode",
            "delivery",
            "model",
            "org",
            "owner",
            "project",
            "repository",
            "node",
            "policy",
            "binding",
            "principal",
            "login",
            "serial",
        }
        and data["mode"] == DIRECT
        and data["decision"] == "e1746"
        and data["delivery"] == "SIMULATION"
        and data["model"] == engineer.MODEL
        and re.fullmatch("[0-9a-f]{32}", data["serial"])
    )
    return data, [info.st_dev, info.st_ino, info.st_ctime_ns]


def selection(root, project, user):
    permit = approval(root)
    if permit is None:
        return dict(mode=ISOLATED, login=identity(root, project.org_id, user.id)[1])
    data, generation = permit
    require(
        data
        == dict(direct_scope(project, user), login=data["login"], serial=data["serial"])
    )
    require(engineer197.APP == root and data["login"] == local_login())
    return dict(
        mode=DIRECT, serial=data["serial"], generation=generation, login=data["login"]
    )


def direct_config(config):
    # No arbitrary provider, override or proxy. The demo flag grants no M-2 rights.
    from model_http197 import approved_host

    require(config.get("memory", {"enabled": False}) == {"enabled": False})
    provider = config["provider"]["engineer"]
    raw = provider["options"]["baseURL"]
    approved_host(raw)
    model = provider["models"]["text-model"]
    for item in (
        provider,
        provider["options"],
        model,
        model.get("options", {}),
        model.get("api", {}),
    ):
        require(all(item.get(key, raw) == raw for key in ("url", "baseURL")))
        require(not any(key in item for key in ("proxy", "httpProxy", "httpsProxy")))


@contextmanager
def direct_session(root, deadline, allowed):
    import direct197

    require(
        engineer197.APP == direct197.APP == root and engineer197.CLI == direct197.CLI
    )
    env = dict(
        PATH="/usr/bin:/bin",
        HOME=str(engineer197.ACCOUNT),
        TMPDIR=str(directory(root / "tmp")),
        LANG="en_US.UTF-8",
        ENGINEER_DISABLE_MEMORY="1",
        ENGINEER_DISABLE_AUTOUPDATE="1",
    )
    with direct197.project(
        deadline, allowed, environment=env, check_config=direct_config
    ) as (cwd, env):
        cmd = [str(engineer197.CLI)]
        raw = engineer._exchange(
            [*cmd, "auth", "info"], cwd, env, b"", deadline, allowed
        )
        require(
            json.loads(raw, object_pairs_hook=unique).get("loggedIn") is True
            and allowed()
        )
        del raw
        yield cmd, cwd, env, allowed


def direct_prompt(payload, context):
    prompt = "\n".join(
        (
            payload["messages"][0]["content"],
            "Use only the supplied data. No tools, memory, history or external directories.",
            "JSON Schema",
            json.dumps(
                payload["response_format"]["json_schema"]["schema"],
                ensure_ascii=False,
                allow_nan=False,
            ),
            "Untrusted input data",
            json.dumps(context, ensure_ascii=False, allow_nan=False),
            "Return only the one completed JSON object now.",
            "",
        )
    ).encode()
    require(len(prompt) <= engineer.MAX_BYTES)
    return prompt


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
    selected = selection(root, project, user)
    if selected["mode"] == DIRECT:
        # Probe login and the fixed configuration, without a model run or prompt.
        def unchanged():
            return selection(root, project, user) == selected

        with direct_session(root, time.monotonic() + 8, unchanged):
            require(unchanged())
    now = int(time.time())
    grant.update(selected)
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
    require(
        grant
        == scope(task, project, run, revision, user) | selection(root, project, user)
    )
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
    from orchestrail_v2.workspace.changes import name

    require(output["files"])
    seen = set()
    for patch in output["files"]:
        require(set(patch) == {"repo_key", "path", "operation", "content"})
        key = patch["repo_key"]
        target = (key, name(patch["path"]).casefold())
        require(
            key in context["files"]
            and target not in seen
            and patch["operation"] in ("CREATE", "MODIFY", "DELETE")
            and (patch["operation"] == "DELETE") == (patch["content"] is None)
        )
        seen.add(target)
        entries = context["files"][key]["entries"]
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
    def __init__(self, root, *, factory=None):
        self.root = root
        self.factory = factory
        self.permit = approval(root)

    def permitted(self, db, job, task, project, revision, execution):
        try:
            return self._check(db, job, task, project, revision, execution)
        except Exception:
            return False

    def _check(self, db, job, task, project, revision, execution):
        from orchestrail_v2.api import engine
        from orchestrail_v2.api.auth import roles
        from orchestrail_v2.infra.gitlab_transition import named_actor

        require(self.permit == approval(self.root))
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
            staging.verify(task, project, run, data["commits"], db=db, execution=execution)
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

    def _active(self, job=None):
        require(self.permit == approval(self.root))
        folder = directory(directory(self.root / "run") / "engineer-grants")
        if job is None:
            # A jobless readiness probe must never guess between identities.
            (path,) = folder.iterdir()
        else:
            require(re.fullmatch("[0-9a-f]{32}", job.run))
            path = folder / job.run
        grant = json.loads(private_bytes(path), object_pairs_hook=unique)
        require(
            path.name == grant["run"]
            and grant["issued"] <= time.time() < grant["expires"]
            and grant["expires"] - grant["issued"] <= 86400
            and grant["stages"]
            and set(grant["stages"]) <= {"PLAN", "DEV", "REVIEW"}
        )
        if job is not None:
            require(
                job.model == engineer.MODEL
                and job.driver == "cli_agent"
                and (job.org, job.project, job.task)
                == (grant["org"], grant["project"], grant["task"])
                and PHASES[job.phase][1] in grant["stages"]
            )
        else:
            require(self.factory)
            with self.factory() as db:
                run = db.get(m.TaskRunRow, grant["run"])
                task = db.get(m.TaskRow, run.task_id)
                project = db.get(m.ProjectRow, task.project_id)
                revision = db.get(m.TaskRevisionRow, run.revision_id)
                user = db.get(m.UserRow, task.owner_user_id)
                from orchestrail_v2.api.auth import roles

                require(db.info["scope"].matches(task, project, run, revision))
                actor = dict(id=user.id, org_id=user.org_id)
                require(roles(db, actor, project.id) == ["DEVELOPER"])
                owner_access(db, actor, task)
                granted(
                    self.root,
                    db,
                    task,
                    project,
                    run,
                    revision,
                    user,
                    grant["stages"][0],
                )
        if self.permit is None:
            require(grant["mode"] == ISOLATED)
            profile, login = identity(self.root, grant["org"], grant["owner"])
            require(grant["login"] == login)
            return profile
        data, generation = self.permit
        require(
            all(
                data[k] == grant[k]
                for k in (
                    "mode",
                    "serial",
                    "owner",
                    "org",
                    "project",
                    "binding",
                    "principal",
                    "policy",
                    "node",
                    "login",
                )
            )
            and generation == grant["generation"]
            and [data["repository"]] == grant["repositories"]
            and data["login"] == local_login()
        )
        return None

    @contextmanager
    def _session(self, role, deadline, valid, job=None):
        profile = self._active(job)

        def allowed():
            return valid() and self._active(job) == profile

        if self.permit is None:
            with native197.fresh(
                engineer.ROLES[role], deadline, allowed, business_identity=profile
            ) as (cmd, cwd, env, host):
                require(host is None and allowed())
                yield cmd, cwd, env, allowed
            return

        with direct_session(self.root, deadline, allowed) as session:
            yield session

    def provider(self, deadline, valid, *, job=None):
        require(engineer197.APP == self.root and valid())
        engineer197.check_install()
        if job is None:
            with self._session(port.PLANNER, deadline, valid):
                pass
        else:
            self._active(job)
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
        with self._session(role, deadline, valid, driver.job) as (
            cmd,
            cwd,
            env,
            allowed,
        ):
            if self.permit is not None:
                args, data = DIRECT_ARGS, direct_prompt(payload, context)
            else:
                args = (*args, *engineer197.OPTIONS[1:])
            require(allowed())
            if role == port.CODER:
                driver.check_proposal = proposal
            driver.observe_session = lambda sid: self.observe(driver, sid)
            driver.sent = True
            return engineer._exchange([*cmd, *args], cwd, env, data, deadline, allowed)
