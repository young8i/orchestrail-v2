from datetime import timedelta
from orchestrail_v2.persistence import models as m
from . import lab
from .control import expired, fingerprint, uid
from ..browser import port
from ..browser.evidence import sensitive, unsafe_image
from ..browser.ego_lite import TAKEOVER, LOCKED
from ..node.registry import EGO
from ..node.state import error
import os
from sqlalchemy import select

__test__ = False


def artifact(db, t, r, d, ac, n, raw, quarantine, *, image=False):
    key = uid()
    bucket = "evidence-quarantine" if quarantine else "evidence-clean"
    if quarantine:
        from ..ai.redaction import contains_credentials

        # Keep a restricted receipt for prohibited pixels or credentials.
        # Never persist the original secret, even via the quarantine bridge.
        if image or contains_credentials(raw.decode("utf-8", "replace")):
            raw = ("Restricted capture " + lab.digest(raw)).encode()
    lab.blob(bucket, key, raw)
    db.add(
        m.ArtifactRow(
            id=key,
            org_id=t.org_id,
            task_id=t.id,
            revision_id=r.revision_id,
            run_id=r.id,
            kind="TRACE" if quarantine and not image else "SCREENSHOT",
            title="测试材料",
            summary="隔离" if quarantine else "脱敏结果",
            round_no=n,
            ac_id=ac,
            step_id=ac + ":" + str(n),
            storage_bucket=bucket,
            object_key=key,
            sha256=lab.digest(raw),
            tested_commits_hash=fingerprint(d["commits"]),
            sanitization_status="QUARANTINED" if quarantine else "CLEAN",
            user_access_until=m.utcnow() + timedelta(days=90),
            audit_retain_until=m.utcnow() + timedelta(days=365),
        )
    )
    return key


def browser_error(r, ac, n, resume, block):
    return error(
        block.code,
        retryable=getattr(block, "retryable", None),
        runner_mode=r.browser_runner,
        profile_policy=r.browser_profile_policy,
        interrupted_ac_id=ac,
        auto_retry_suppressed=True,
        task_space_name=f"orchestrail-{r.id}-r{n}",
        step_round=n,
        reason=block.reason,
        mcp_fallback_hint=block.code == "EGO_LITE_UNAVAILABLE",
        handback=block.retryable is not False and (block.code == TAKEOVER or bool(resume.get("handback"))),
        locked_by_hint="ANOTHER_TEST" if block.code == LOCKED else None,
    )


def capture(db, r, v, d, lease, n, ac, content, previous):
    import httpx

    resume = d.get("browser_resume") or {}
    desktop = r.browser_runner == EGO
    if r.dispatch_mode == "TEMPORAL" and not os.getenv("ORCHESTRAIL_DOCKER_IMAGE"):
        raise RuntimeError("missing isolated runtime")
    if resume.get("held_lease") and (
        not previous
        or previous.run_id != r.id
        or previous.node_id != r.node_id
        or previous.tested_commits_hash != fingerprint(d["commits"])
        or previous.status != "HANDOFF"
        or expired(previous.expires_at)
    ):
        raise port.BrowserBlock(TAKEOVER, "HANDLE_LOST", retryable=False)
    with lab.serve(
        lease,
        content,
        run=r.id,
        existing=bool(previous),
        keep=lambda: bool(
            r.last_browser_error and r.last_browser_error.get("handback")
        ),
    ) as url:
        step = port.Step(url, r.id, resume.get("step_round", n), ac, resume or None)
        try:
            driver = port.runner(
                r.browser_runner,
                offline=bool(
                    db.info.get("sandbox")
                    and v.delivery_mode == "SIMULATION"
                    and r.dispatch_mode == "LOCAL_TICK"
                ),
            )
            observation = driver.run(step)
        except port.BrowserBlock as block:
            r.last_browser_error = browser_error(r, ac, step.round_no, resume, block)
            return None
        except Exception:
            if desktop:
                r.last_browser_error = browser_error(
                    r, ac, step.round_no, resume, port.BrowserBlock()
                )
                return None
            raise
        ok = observation.passed
        if d.get("prior_delivery"):
            for page in range(2, d["generation"] + 1):
                if "order-api" in d["keys"]:
                    ok = ok and httpx.get(
                        url + f"/api/order/{page}", trust_env=False
                    ).json() == {"status": "paid"}
                if "shop-web" in d["keys"]:
                    ok = (
                        ok
                        and f'<section data-page="{page}">paid</section>'
                        in httpx.get(url + "/", trust_env=False).text
                    )
        return port.Observation(
            ok, observation.excerpt, observation.screenshot, observation.version
        )


def test_step(db, t, r, x, v):
    from .engine import files, transition

    d = x.data
    r.testing_started_at = r.testing_started_at or m.utcnow()
    plan = db.get(m.PlanVersionRow, r.approved_plan_id)
    if d.get("real_git"):
        from ..runner import pipeline

        return pipeline.advance(db, t, r, x, v, db.get(m.ProjectRow, t.project_id), plan)
    cases = plan.snapshot["testcases"]
    n = len(d["reports"]) + 1
    resume = d.get("browser_resume") or {}
    previous = (
        db.get(m.TestServiceLeaseRow, resume["held_lease"])
        if resume.get("held_lease")
        else None
    )
    lease = previous.id if previous else uid()
    content = files(r.id, d["commits"])
    outcome = "ENV_INTERRUPTED"
    raw = shot = version = None
    try:
        result = capture(db, r, v, d, lease, n, cases[0]["ac_id"], content, previous)
        if result:
            raw, shot, version = result.excerpt, result.screenshot, result.version
            outcome = (
                ("PASS" if result.passed else "FUNCTIONAL_FAILURE")
                if shot
                else "EVIDENCE_INCOMPLETE"
            )
    except Exception as exc:
        # Raw exceptions, browser output and page bodies are never recorded.
        if r.browser_runner == EGO:
            r.last_browser_error = browser_error(
                r,
                cases[0]["ac_id"],
                resume.get("step_round", n),
                resume,
                exc if isinstance(exc, port.BrowserBlock) else port.BrowserBlock(),
            )
    now = m.utcnow()
    digest = fingerprint(d["commits"])
    held = bool(r.last_browser_error and r.last_browser_error.get("handback"))
    if held:
        r.last_browser_error = dict(r.last_browser_error, held_lease=lease)
    status = "HANDOFF" if held else "READY" if raw else "INTERRUPTED"
    if previous:
        previous.status = status
        if not held and os.getenv("ORCHESTRAIL_DOCKER_IMAGE"):
            from ..infra.runtime import DockerRuntimeAdapter

            DockerRuntimeAdapter(
                r.id, lease, os.environ["ORCHESTRAIL_DOCKER_IMAGE"]
            ).stop()
    else:
        db.add(
            m.TestServiceLeaseRow(
                id=lease,
                task_id=t.id,
                revision_id=v.id,
                run_id=r.id,
                node_id=r.node_id,
                tested_commits_hash=digest,
                snapshot_manifest_ref="git:" + digest,
                endpoint_token_hash=fingerprint(lease),
                status=status,
                ready_at=now if raw or held else None,
                expires_at=now + timedelta(hours=24) if raw or held else None,
            )
        )
    bad_shot = bool(shot and unsafe_image(shot))
    bad_excerpt = bool(raw and sensitive(raw))
    results = []
    for a in cases:
        ac = a["ac_id"]
        ids = (
            [artifact(db, t, r, d, ac, n, shot, False)] if shot and not bad_shot else []
        )
        count = 0
        for data, flagged, image in ((shot, bad_shot, True), (raw, bad_excerpt, False)):
            if flagged and not db.scalar(
                select(m.ArtifactRow.id).filter_by(
                    run_id=r.id,
                    ac_id=ac,
                    tested_commits_hash=digest,
                    sha256=lab.digest(data),
                    sanitization_status="REPLACED",
                )
            ):
                artifact(db, t, r, d, ac, n, data, True, image=image)
                count += 1
        if count or bad_shot:
            outcome = "EVIDENCE_INCOMPLETE"
        results.append(
            dict(
                ac_id=ac,
                status=outcome,
                expected="paid",
                failure_reason=None if outcome == "PASS" else outcome,
                actual="paid" if outcome == "PASS" else "未通过",
                sanitized_screenshots=ids,
                quarantined_count=count,
            )
        )
    report = dict(
        preview_mode="MANAGED_PREVIEW",
        manual_code_edit=bool(d["manual"]),
        testcase_digest=plan.testcase_artifact_ref,
        round_no=n,
        run_id=r.id,
        executed_node_id=r.node_id,
        tested_commits_map=d["commits"],
        tested_commits_hash=digest,
        lease_id=lease,
        outcome_category=outcome,
        env_retry_count=d["retry"],
        counts_against_fix_limit=bool(d["charged"] and not r.last_browser_error),
        ac_results=results,
        browser_run=dict(
            runner_mode=r.browser_runner,
            runner_version=version,
            profile_policy=r.browser_profile_policy,
            task_space_name=f"orchestrail-{r.id}-r{resume.get('step_round', n)}"
            if r.browser_runner == EGO
            else None,
            user_takeover_detected=held or bool(resume.get("handback")),
            finished_cleanly=bool(raw and not r.last_browser_error),
            sanitized_screenshot_count=sum(
                len(item["sanitized_screenshots"]) for item in results
            ),
            quarantined_count=sum(item["quarantined_count"] for item in results),
        ),
    )
    phase = {
        "PASS": "REVIEW",
        "FUNCTIONAL_FAILURE": "FIX"
        if v.fix_rounds_used < 3
        else "FIX_ROUNDS_EXHAUSTED",
        "ENV_INTERRUPTED": "TEST"
        if not d["retry"] and not r.last_browser_error
        else outcome,
        "EVIDENCE_INCOMPLETE": "TEST" if not d["recap"] and not bad_shot else outcome,
    }[outcome]
    transition(
        db,
        t,
        x,
        phase,
        reports=[*d["reports"], report],
        browser_resume=None,
        browser_blocked=bool(r.last_browser_error),
        handle_lost=(r.last_browser_error or {}).get("retryable") is False,
        retry=min(
            1,
            d["retry"] + int(outcome == "ENV_INTERRUPTED" and not r.last_browser_error),
        ),
        recap=min(1, d["recap"] + int(outcome == "EVIDENCE_INCOMPLETE")),
        charged=False,
    )
