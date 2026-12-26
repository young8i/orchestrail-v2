from datetime import timedelta
from orchestrail_v2.persistence import models as m
from . import lab
from .control import fingerprint, uid
from sqlalchemy import select

__test__ = False


def artifact(db, t, r, d, ac, n, raw, quarantine):
    key = uid()
    bucket = "evidence-quarantine" if quarantine else "evidence-clean"
    lab.blob(bucket, key, raw)
    db.add(
        m.ArtifactRow(
            id=key,
            org_id=t.org_id,
            task_id=t.id,
            revision_id=r.revision_id,
            run_id=r.id,
            kind="TRACE" if quarantine else "SCREENSHOT",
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


def test_step(db, t, r, x, v):
    from .engine import files, transition

    d = x.data
    r.testing_started_at = r.testing_started_at or m.utcnow()
    lease = uid()
    content = files(r.id, d["commits"])
    outcome = "ENV_INTERRUPTED"
    raw = shot = None
    try:
        with lab.serve(lease, content, run=r.id) as url:
            ok, raw, shot = lab.probe(url)
            if d.get("prior_delivery"):
                import httpx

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
        outcome = ("PASS" if ok else "FUNCTIONAL_FAILURE") if shot else "EVIDENCE_INCOMPLETE"
    except Exception:
        # Never propagate browser logs or page bodies to timeline, audits or workflow history.
        outcome = "ENV_INTERRUPTED"
    now = m.utcnow()
    digest = fingerprint(d["commits"])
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
            status="READY" if raw else "INTERRUPTED",
            ready_at=now if raw else None,
            expires_at=now + timedelta(hours=24) if raw else None,
        )
    )
    n = len(d["reports"]) + 1
    results = []
    plan = db.get(m.PlanVersionRow, r.approved_plan_id)
    for a in plan.snapshot["testcases"]:
        ac = a["ac_id"]
        ids = [artifact(db, t, r, d, ac, n, shot, False)] if shot else []
        suspect = bool(raw and lab.SENSITIVE.search(raw.decode()))
        if suspect and db.scalar(
            select(m.ArtifactRow.id).filter_by(
                run_id=r.id,
                ac_id=ac,
                tested_commits_hash=digest,
                sha256=lab.digest(raw),
                sanitization_status="REPLACED",
            )
        ):
            suspect = False
        if suspect:
            artifact(db, t, r, d, ac, n, raw, True)
            outcome = "EVIDENCE_INCOMPLETE"
        results.append(
            dict(
                ac_id=ac,
                status=outcome,
                expected="paid",
                failure_reason=None if outcome == "PASS" else outcome,
                actual="paid" if outcome == "PASS" else "未通过",
                sanitized_screenshots=ids,
                quarantined_count=int(suspect),
            )
        )
    report = dict(
        manual_code_edit=bool(d["manual"]),
        testcase_digest=plan.testcase_artifact_ref,
        round_no=n,
        run_id=r.id,
        tested_commits_map=d["commits"],
        tested_commits_hash=digest,
        lease_id=lease,
        outcome_category=outcome,
        env_retry_count=d["retry"],
        counts_against_fix_limit=d["charged"],
        ac_results=results,
    )
    phase = {
        "PASS": "REVIEW",
        "FUNCTIONAL_FAILURE": "FIX" if v.fix_rounds_used < 3 else "FIX_ROUNDS_EXHAUSTED",
        "ENV_INTERRUPTED": "TEST" if not d["retry"] else outcome,
        "EVIDENCE_INCOMPLETE": "TEST" if not d["recap"] else outcome,
    }[outcome]
    transition(
        db,
        t,
        x,
        phase,
        reports=[*d["reports"], report],
        retry=min(1, d["retry"] + int(outcome == "ENV_INTERRUPTED")),
        recap=min(1, d["recap"] + int(outcome == "EVIDENCE_INCOMPLETE")),
        charged=False,
    )
