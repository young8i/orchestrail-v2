"""Private in-process simulation fixture. No CLI entry point or persistent app identity."""

from contextlib import ExitStack
from functools import partial
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import os

from sqlalchemy import select


def check(condition):
    if not condition:
        raise ValueError


def exercise(directory, binding, emit):
    import direct197
    import native197 as n
    import service
    from fastapi.testclient import TestClient
    from orchestrail_v2.ai import ledger, port
    from orchestrail_v2.ai.drivers import engineer as eng, engineer_trace as trace
    from orchestrail_v2.api import app as module, engine, lab
    from orchestrail_v2.delivery.builtin_gitlab import BuiltinGitLabDeliveryService
    from orchestrail_v2.persistence import models as m

    check(engine.NODE == service.NODE)
    check(directory.resolve() == directory and directory.stat().st_mode & 0o077 == 0)
    check(os.getenv("ORCHESTRAIL_LAB") == str(directory))
    owner = "synthetic197"
    remote_attempts = []
    local = lab.git

    def seed(db):
        service.project(db, owner, "fixture", "https://example.invalid")
        db.commit()

    def safe_git(path, *args):
        if args[0] in ("push", "pull", "fetch", "clone", "ls-remote") or (
            args[0] == "remote" and len(args) > 1
        ):
            remote_attempts.append(1)
            raise AssertionError
        check(Path(path).resolve().is_relative_to(directory))
        return local(path, *args)

    with ExitStack() as stack:
        stack.enter_context(patch.object(module, "seed_v2_1_demo_data", seed))
        stack.enter_context(patch.object(lab, "git", safe_git))
        gitlab = stack.enter_context(
            patch.object(
                BuiltinGitLabDeliveryService, "__init__", side_effect=AssertionError
            )
        )
        app = module.create_app("sqlite://", env="test", allow_sandbox_auth=True)
        stack.callback(app.state.engine.dispose)
        check(app.state.pilot is None and app.state.execution)
        factory = app.state.session_factory
        eng.bind_native(binding.provider, partial(direct197.permitted, owner=owner))
        client = stack.enter_context(
            TestClient(
                app, base_url="http://testserver/v2/", headers={"X-Actor-Id": owner}
            )
        )

        def post(route, **body):
            check(direct197.permitted_write("POST", "/v2/" + route, body))
            response = client.post(
                route, json=body, headers={"Idempotency-Key": uuid4().hex}
            )
            check(response.is_success)
            return response.json()

        def get(route):
            response = client.get(route)
            check(response.is_success)
            return response.json()

        def view():
            return get(path + "/execution")

        def tick(phase):
            check(phase in {"PLAN", "BIND", "DEVELOP", "FIX", "REVIEW", "TEST"})
            with trace.capture(diagnose=True) as t:
                try:
                    engine.tick(factory)
                finally:
                    steps = [s for s in t.rows if s["stage"] == "RUN"]
                    summary = dict(
                        phase=phase,
                        runs=len(steps),
                        protocol=t.protocol,
                        metadata_verified=any(
                            s["stage"] == "WORK_ROLE" and s["result"] == "OK"
                            for s in t.rows
                        ),
                        stages=[s["stage"] for s in t.rows if s["result"] != "OK"],
                    )
                    if steps:
                        r = steps[-1]
                        summary.update(
                            {
                                k: r[k]
                                for k in (
                                    "started",
                                    "ended",
                                    "stdin_done",
                                    "exit",
                                    "signal",
                                    "result",
                                    "ms",
                                    "reason",
                                )
                                if k in r
                            }
                        )
                    emit(summary)
            with factory() as db:
                rows = ledger.rows(db, db.get(m.TaskRow, task))
                check(rows)
                a = rows[-1]
                emit(
                    dict(
                        ledger_steps=len(rows),
                        ok=a.status == "SUCCEEDED",
                        estimated=a.cost_estimated,
                        input=a.input_tokens,
                        output=a.output_tokens,
                        amount=str(a.cost_usd),
                        ms=a.duration_ms,
                        budget=ledger.budget(
                            db,
                            db.get(m.TaskRow, task),
                            db.get(m.ProjectRow, "mall-core"),
                        )["status"],
                        validation_error=a.error_code == port.INVALID,
                    )
                )
                check(a.status == "SUCCEEDED")
                check(not remote_attempts and not gitlab.called)

        check(not get("health")["real_delivery_enabled"])
        task = post(
            "tasks",
            project_id="mall-core",
            title=direct197.TITLE,
            goal=n.GOAL,
            acceptance_criteria=n.CRITERIA,
            task_type="FEATURE",
            primary_source=None,
            extra_sources=[],
            split_from_task_id=None,
            split_reason=None,
        )["task_id"]
        path = "tasks/" + task
        run = post(
            path + "/revisions",
            mode="SUBMIT_INITIAL",
            expected_state_version=1,
            delivery_mode="SIMULATION",
            goal=n.GOAL,
            acceptance_criteria=n.CRITERIA,
        )["run_id"]
        tick("PLAN")
        detail = get(path)
        plan = detail["plan_versions"][-1]
        (decision,) = detail["open_decisions"]
        check(set(plan["confirmed_repos"]) == set(n.REPOS))
        check(not (directory / run).exists())
        confirm = {
            key: plan[key]
            for key in (
                "plan_version_id",
                "testcase_digest",
                "confirmed_repos",
                "repo_baselines",
            )
        }
        post(
            "decisions/" + decision["id"] + "/resolve",
            expected_state_version=detail["task"]["state_version"],
            expected_todo_version=decision["todo_version"],
            action="CONFIRM",
            payload=confirm,
        )
        tick("BIND")
        post(
            path + "/repo-write-grants",
            expected_state_version=view()["state_version"],
            repo_keys=confirm["confirmed_repos"],
            reason="合成双仓模拟",
        )
        for _ in range(10):
            phase = view()["phase"]
            if phase == "PREFLIGHT":
                break
            check(phase in ("DEVELOP", "FIX", "TEST", "REVIEW"))
            tick(phase)
        check(view()["phase"] == "PREFLIGHT")
        with factory() as db:
            data = db.get(m.Execution, run).data
            check(
                len(binding.sessions) == len(ledger.rows(db, db.get(m.TaskRow, task)))
            )
            check(
                ledger.limit(
                    ledger.budget(
                        db,
                        db.get(m.TaskRow, task),
                        db.get(m.ProjectRow, "mall-core"),
                        1,
                    )
                )
                == port.SOFT
            )
            check(
                ledger.limit(
                    ledger.budget(
                        db,
                        db.get(m.TaskRow, task),
                        db.get(m.ProjectRow, "mall-core"),
                        3,
                    )
                )
                == port.HARD
            )
        report = data["reports"][-1]
        review = data["reviews"][-1]
        check(report["outcome_category"] == "PASS" and review["verdict"] == "PASS")
        check(
            report["tested_commits_map"]
            == review["reviewed_commits_map"]
            == lab.snapshot(run, n.REPOS)
            == data["commits"]
        )
        check(report["testcase_digest"] == plan["testcase_digest"])
        stream = client.get(path + "/events?follow=false")
        check(stream.is_success and "event: ai_execution_updated" in stream.text)
        frames = stream.text.strip().split("\n\n")
        position = next(i for i, f in enumerate(frames) if f.startswith("id: ai-"))
        identifier = frames[position - 1].splitlines()[0].removeprefix("id: ")
        check(identifier.isdigit())
        resume = client.get(
            path + "/events?follow=false", headers={"Last-Event-ID": identifier}
        )
        check(
            resume.is_success and resume.text.strip().split("\n\n") == frames[position:]
        )
        preview = "http://testserver/preview/" + report["lease_id"] + "/"

        def verify_preview():
            check(get(preview + "api/order") == {"status": "paid"})
            check("<output>paid</output>" in client.get(preview).text)
            check(all(not lab.git(lab.tree(run, k), "remote") for k in n.REPOS))

        verify_preview()
        pre = post(
            path + "/delivery-preflight", expected_state_version=view()["state_version"]
        )
        check(pre["ready"])
        result = post(
            path + "/deliveries/simulate",
            expected_state_version=pre["state_version"],
            **{k: pre[k] for k in ("preflight_id", "binding_hash", "decision_id")},
        )
        check(
            result["mode"] == "SIMULATION"
            and result["real_remote_writes"] == 0
            and not result["can_enter_acceptance"]
        )
        verify_preview()
        with factory() as db:
            delivery = db.scalars(select(m.DeliveryRow)).one()
            repos = db.scalars(select(m.DeliveryRepoRow)).all()
            check(
                len(repos) == 2
                and all(
                    repo.tested_commit == data["commits"][repo.repo_key]
                    and repo.merge_state == "SIMULATED_NO_MR"
                    and not repo.mr_ref
                    and repo.delivery_id == delivery.id
                    for repo in repos
                )
            )
        check(not gitlab.called and not remote_attempts)
        emit(
            dict(
                complete=True,
                preview_before_after=True,
                versions_match=True,
                real_remote_writes=0,
                clients=gitlab.call_count,
                remote_attempts=len(remote_attempts),
                sessions=len(binding.sessions),
                dry_run=True,
                acceptance=False,
                sse_resume=True,
                soft_hard=True,
            )
        )
