"""Advance one approved check per existing TEST activity, inside the run fence."""

from datetime import timedelta

from ..api import lab
from ..api.control import fingerprint, uid, event
from ..api.test_activity import artifact, browser_error
from ..browser import port
from ..browser.evidence import unsafe_image, sensitive
from ..persistence import models as m
from ..workspace import registry as reg
from . import preview
from .process import execute
from .profile import profile


def save(db, task, run, data, n, command, result):
    status = result.status
    restricted = status == "QUARANTINED"
    key = uid()
    step_id = uid()
    db.add(
        m.ArtifactRow(
            id=key,
            org_id=task.org_id,
            task_id=task.id,
            revision_id=run.revision_id,
            run_id=run.id,
            kind="COMMAND_LOG",
            title="受控检查",
            summary=command.slot,
            round_no=n,
            ac_id=command.repo_key,
            step_id=step_id,
            storage_bucket=("evidence-quarantine" if restricted else "evidence-clean"),
            object_key=key,
            sha256=lab.digest(result.data),
            tested_commits_hash=fingerprint(data["commits"]),
            sanitization_status="QUARANTINED" if restricted else "CLEAN",
            user_access_until=m.utcnow() + timedelta(days=90),
            audit_retain_until=m.utcnow() + timedelta(days=365),
        )
    )
    lab.blob("evidence-quarantine" if restricted else "evidence-clean", key, result.data)
    return dict(
        step_id=step_id,
        repo_key=command.repo_key,
        slot=command.slot,
        status=status,
        exit_code=result.exit_code,
        duration_ms=result.duration_ms,
        failure_category=result.category,
        counts_against_fix_limit=False,
        sanitization_status="QUARANTINED" if restricted else "CLEAN",
        log_artifact_id=None if restricted else key,
        truncated=result.truncated,
        summary=f"{command.slot} · {status}",
    )


def browser(db, task, run, d, n, service, config, cases):
    results = []
    version = None
    outcome = "PASS"
    resume = d.get("browser_resume") or {}

    def prepare(ac):
        options = config.cases.get(ac, {})
        return port.Step(
            service.url,
            run.id,
            resume.get("step_round", n),
            ac,
            resume or None,
            managed=True,
            path=options.get("path", ""),
            expected=options.get("expected", ""),
        )

    batch = None
    if run.browser_runner == port.EGO:
        # Hand back the interrupted page before navigating to the other cases.
        cases = sorted(cases, key=lambda case: case["ac_id"] != resume.get("interrupted_ac_id"))
        batch = port.runner(port.EGO).managed_results([prepare(c["ac_id"]) for c in cases])
    for case in cases:
        ac = case["ac_id"]
        screenshots = []
        restricted = 0
        try:
            observation = (
                batch[ac] if batch is not None else port.runner(run.browser_runner).run(prepare(ac))
            )
            if isinstance(observation, port.BrowserBlock):
                raise observation
            version = observation.version
            shot = observation.screenshot
            if not shot or unsafe_image(shot) or sensitive(observation.excerpt):
                outcome = "EVIDENCE_INCOMPLETE"
                if shot:
                    artifact(db, task, run, d, ac, n, shot, True, image=True)
                    restricted = 1
            else:
                screenshots.append(artifact(db, task, run, d, ac, n, shot, False))
                if not observation.passed:
                    outcome = "FUNCTIONAL_FAILURE"
        except port.BrowserBlock as block:
            run.last_browser_error = browser_error(
                run, ac, resume.get("step_round", n), resume, block
            )
            outcome = "ENV_INTERRUPTED"
        except Exception:
            outcome = "ENV_INTERRUPTED"
        results.append(
            dict(
                ac_id=ac,
                status=outcome,
                expected="项目预览检查",
                failure_reason=None if outcome == "PASS" else outcome,
                actual="通过" if outcome == "PASS" else "未通过",
                sanitized_screenshots=screenshots,
                quarantined_count=restricted,
            )
        )
        if outcome != "PASS":
            break
    return (
        outcome,
        results,
        dict(
            runner_mode=run.browser_runner,
            runner_version=version,
            profile_policy=run.browser_profile_policy,
            user_takeover_detected=bool((run.last_browser_error or {}).get("handback")),
            finished_cleanly=outcome == "PASS",
            sanitized_screenshot_count=sum(len(a["sanitized_screenshots"]) for a in results),
            quarantined_count=sum(a["quarantined_count"] for a in results),
        ),
    )


def advance(db, task, run, x, revision, project, plan):
    from ..api.engine import transition

    d = x.data
    config = profile(project)
    commands = config.steps
    n = len(d["reports"]) + 1
    digest = fingerprint(d["commits"])
    resume = d.get("browser_resume") or {}
    held = resume.get("held_lease")
    lease_id = held or uid()
    steps = list(d.get("pending_commands") or [])
    timeout = None
    mode = d["preview_mode"]
    service = None
    outcome = "PASS"
    evidence = None
    results = []
    started = None
    if not held:
        for step in commands[len(steps) :]:
            result = execute(
                project,
                lab.tree(run.id, step.repo_key),
                step,
                port=service.process.port if service else None,
            )
            if result.service:
                service = preview.attach(lease_id, result.service, run.id, digest, session=db)
                started = (len(steps), step, result)
                continue
            steps.append(save(db, task, run, d, n, step, result))
            if result.category:
                if result.status == "COMMAND_TIMEOUT":
                    timeout = step.timeout
                outcome = result.category
                break
            if len(steps) < len(commands) and not service:
                x.data = dict(d, pending_commands=steps)
                event(db, task, "受控检查步骤完成")
                return
    else:
        steps = d["reports"][-1]["command_steps"]
        service = preview.SERVICES.get(held)
    if mode == reg.MANAGED and outcome == "PASS":
        from ..api.control import expired

        lease = db.get(m.TestServiceLeaseRow, held) if held else None
        valid_resume = not held or (
            lease
            and lease.status == "HANDOFF"
            and not expired(lease.expires_at)
            and lease.run_id == run.id
            and lease.node_id == run.node_id
            and lease.tested_commits_hash == digest
        )
        if valid_resume and service and service.digest == digest and service.run == run.id:
            outcome, results, evidence = browser(
                db, task, run, d, n, service, config, plan.snapshot["testcases"]
            )
        else:
            outcome = "ENV_INTERRUPTED"
            if held:
                from ..node.state import error

                run.last_browser_error = error(
                    "EGO_LITE_USER_TAKEOVER",
                    retryable=False,
                    reason="HANDLE_LOST",
                    runner_mode=run.browser_runner,
                    task_space_name=resume.get("task_space_name"),
                    interrupted_ac_id=resume.get("interrupted_ac_id"),
                    auto_retry_suppressed=True,
                )
    if started:
        index, command, result = started
        stream = service.process.output
        restricted, log = stream.snapshot()
        result.data = log if restricted else b"Preview process started"
        result.truncated = stream.total > preview.LIMIT
        if restricted:
            result.status = "QUARANTINED"
            outcome = result.category
        steps.insert(index, save(db, task, run, d, n, command, result))
    if mode == reg.HEADLESS:
        results = [
            dict(
                ac_id=case["ac_id"],
                status=outcome,
                expected="受控构建和自测",
                failure_reason=None if outcome == "PASS" else outcome,
                actual=outcome,
                sanitized_screenshots=[],
                quarantined_count=sum(s["status"] == "QUARANTINED" for s in steps),
            )
            for case in plan.snapshot["testcases"]
        ]
    if service and service.process.output.quarantined:
        outcome = "EVIDENCE_INCOMPLETE"
    handoff = bool((run.last_browser_error or {}).get("handback"))
    if handoff:
        run.last_browser_error = dict(run.last_browser_error, held_lease=lease_id)
    if service and (outcome == "PASS" or handoff):
        status = "HANDOFF" if handoff else "READY"
        if held:
            db.get(m.TestServiceLeaseRow, held).status = status
        else:
            now = m.utcnow()
            db.add(
                m.TestServiceLeaseRow(
                    id=lease_id,
                    task_id=task.id,
                    revision_id=revision.id,
                    run_id=run.id,
                    node_id=run.node_id,
                    tested_commits_hash=digest,
                    snapshot_manifest_ref="git:" + digest,
                    endpoint_token_hash=fingerprint(lease_id),
                    status=status,
                    ready_at=now,
                    expires_at=now + timedelta(hours=24),
                )
            )
    elif service:
        preview.release(lease_id)
    report = dict(
        round_no=n,
        run_id=run.id,
        executed_node_id=run.node_id,
        lease_id=lease_id,
        preview_mode=mode,
        command_steps=steps,
        tested_commits_map=d["commits"],
        tested_commits_hash=digest,
        testcase_digest=plan.testcase_artifact_ref,
        ac_results=results,
        browser_run=evidence,
        manual_code_edit=bool(d["manual"]),
        counts_against_fix_limit=bool(d["charged"] and outcome in ("PASS", "FUNCTIONAL_FAILURE")),
        outcome_category=outcome,
        env_retry_count=d["retry"],
    )
    phase = {
        "PASS": "REVIEW",
        "FUNCTIONAL_FAILURE": "FIX" if revision.fix_rounds_used < 3 else "FIX_ROUNDS_EXHAUSTED",
        "ENV_INTERRUPTED": "TEST" if not d["retry"] and not run.last_browser_error else outcome,
        "EVIDENCE_INCOMPLETE": outcome,
    }[outcome]
    transition(
        db,
        task,
        x,
        phase,
        reports=[*d["reports"], report],
        pending_commands=[],
        browser_resume=None,
        browser_blocked=bool(run.last_browser_error),
        handle_lost=(run.last_browser_error or {}).get("retryable") is False,
        last_timeout=timeout,
        retry=int(outcome == "ENV_INTERRUPTED"),
        charged=False,
    )
