"""PG16 and independent relay, node, CLI and security processes. Only lease time moves."""

import hmac
import json
import time
from types import SimpleNamespace as Stub
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

import test_m2_runtime as suite
from test_m2_runtime import (
    ORG,
    OWNER,
    REPO,
    PROJECT,
    TARGETS,
    drive,
    answers,
    binding,
    dispatched,
)
from test_mn01_review import home as installation
from orchestrail_v2.api import engine, lab
from orchestrail_v2.api.control import expired, owner_access
from orchestrail_v2.workspace import staging, git
from orchestrail_v2.persistence import models as m

home = installation


def setup(home, monkeypatch):
    switch = home.ROOT / "run/simulated-handoff-expiry"
    monkeypatch.setattr(
        staging,
        "time",
        Stub(
            time=lambda: time.time()
            + (3601 * int(switch.read_text() or "1") if switch.exists() else 0)
        ),
    )

    # Choose a real operator grant well above one hour. Only handoff time moves.
    def inputs(*values):
        if values[-3:] == ("3", "3600", "SIMULATION"):
            values = (*values[:-2], "86400", "SIMULATION")
        return answers(*values)

    monkeypatch.setattr(suite, "answers", inputs)
    return switch


def check(w, tree, phase, *, late=False, receipt=None):
    import m2_runtime

    with w.factory() as db:
        r = db.get(m.TaskRunRow, w.run)
        t = db.get(m.TaskRow, r.task_id)
        p = db.get(m.ProjectRow, PROJECT)
        v = db.get(m.TaskRevisionRow, r.revision_id)
        x = db.get(m.Execution, w.run)
        assert x.phase == phase and t.active_run_id == w.run and r.status == "RUNNING"
        owner_access(db, dict(id=OWNER, org_id=ORG), t)
        assert v.delivery_mode == "SIMULATION" and v.fix_rounds_used == 0
        assert r.approved_plan_id and db.get(m.PlanVersionRow, r.approved_plan_id).run_id == w.run
        assert engine.writable(db, t, p, x, [REPO])
        relay = m2_runtime.Scope(w.root, "relay")
        assert relay.matches(t, p, r, v) and relay.allowed(
            db, dict(id=OWNER, org_id=ORG), p, "DEVELOPER"
        )
        assert all(relay.can_dispatch(db, t, p, r, v, c) for c in ("DEVELOP", "REVIEW"))
        assert not r.last_browser_error
        for d in db.scalars(select(m.DecisionRow).filter_by(run_id=r.id, status="OPEN")):
            assert not expired(d.expires_at)
        grant = json.loads((w.root / "run/engineer-grants" / w.run).read_text())
        assert grant["expires"] > time.time() + 3601
        snap = r.workspace_snapshot
        assert receipt is None or all(snap[k] == receipt[k] for k in ("binding", "heads", "staged"))
        assert hmac.compare_digest(
            snap["staged"]["tag"],
            staging.tag(t, p, r, snap["heads"], snap["staged"]["issued"]),
        )
        assert snap["heads"] == x.data["heads"] == {REPO: w.server.initial[REPO]}
        assert lab.git(tree, "rev-parse", "refs/heads/" + TARGETS[REPO]) == snap["heads"][REPO]
        assert lab.git(tree, "rev-parse", "HEAD^") == snap["heads"][REPO]
        assert lab.git(tree, "rev-parse", "HEAD") == x.data["commits"][REPO] != snap["heads"][REPO]
        assert git.linked(lab.root(), r.id, REPO, PROJECT) == tree
        assert not lab.git(tree, "status", "--porcelain") and not lab.git(tree, "remote")
        assert not lab.git(tree, "branch", "--show-current")
        assert not w.server.writes and not db.scalar(
            select(m.DeliveryRow.id).filter_by(run_id=w.run)
        )
        if x.data["reports"]:
            assert x.data["reports"][-1]["tested_commits_map"] == x.data["commits"]
        if phase in ("REVIEW", "PREFLIGHT"):
            assert x.data["reports"][-1]["outcome_category"] == "PASS"
            assert all(s["status"] == "PASS" for s in x.data["reports"][-1]["command_steps"])
        if phase == "PREFLIGHT":
            review = x.data["reviews"][-1]
            assert (
                review["verdict"] == "PASS" and review["reviewed_commits_map"] == x.data["commits"]
            )
        else:
            assert not x.data["reviews"]
        age = staging._verified_age(t, p, r, x.data["commits"])
        assert 0 <= age and (age > 3600) == late
        if late:
            with pytest.raises(HTTPException) as exc:
                staging.verify(t, p, r, x.data["commits"], db=db, execution=x)
            assert (
                exc.value.status_code == 503
                and exc.value.detail["details"]["reason"] == "INVALID_HANDOFF"
            )
        else:
            staging.verify(t, p, r, x.data["commits"], db=db, execution=x)
        return snap


def renew(w):
    import m2

    return m2.operate(
        w.root,
        ["renew"],
        answers("synthetic", ORG, PROJECT, w.path.split("/")[-1], w.run, OWNER, "RENEW"),
    )


def refused(w):
    with pytest.raises(ValueError):
        renew(w)


def action(w, suffix, status, **kwargs):
    row = w.step(suffix, status, **kwargs)
    if status == 503:
        assert row["error"]["code"] == "REAL_REPO_MIRROR_UNAVAILABLE"
        assert row["error"]["details"]["reason"] == "INVALID_HANDOFF"
    return row


def run_test(w):
    for _ in range(7):
        if w.get("/execution")["phase"] != "TEST":
            break
        assert drive(w.node, w.run)
    assert w.get("/execution")["phase"] == "REVIEW"


def halt(w, phase):
    assert drive(w.node, w.run)
    with w.factory() as db:
        r = db.get(m.TaskRunRow, w.run)
        assert r.last_node_error["reason"] == "INVALID_HANDOFF"
        assert r.last_node_error["code"] == "REAL_REPO_MIRROR_UNAVAILABLE"
        assert db.get(m.Execution, w.run).phase == phase
    assert not drive(w.node, w.run)


def params(plan):
    return {k: plan[k] for k in ("preflight_id", "decision_id", "binding_hash")}


def finish(w, plan=None):
    plan = plan or w.step("delivery-preflight")
    assert plan["ready"]
    result = w.step("deliveries/simulate", **params(plan))
    assert result["real_remote_writes"] == 0 and result["can_enter_acceptance"] is False
    with w.factory() as db:
        assert db.get(m.Execution, w.run).phase == "SIMULATED"
        delivery = db.scalars(select(m.DeliveryRow).filter_by(run_id=w.run)).one()
        assert delivery.real_remote_writes == 0 and delivery.can_enter_acceptance is False
        assert db.get(m.TaskRunRow, w.run).status == "COMPLETED"
        assert db.get(m.DecisionRow, plan["decision_id"]).status == "RESOLVED"
    assert not w.server.writes


@pytest.mark.parametrize("point", ["review", "preflight", "confirm", "handover", "managed"])
def test_delay(home, monkeypatch, point):
    switch = setup(home, monkeypatch)
    with suite.business(home, monkeypatch, managed=point == "managed") as w:
        tree = suite.develop(w)
        receipt = check(w, tree, "TEST")
        plan = None
        if point == "handover":
            w.step("handover/request", 202, repo_keys=[REPO], reason="owner examination")
            assert drive(w.node, w.run)
            phase = "OWNER_HANDOVER"
        else:
            run_test(w)
            phase = "REVIEW"
            if point != "review":
                assert drive(w.node, w.run)
                phase = "PREFLIGHT"
            if point == "confirm":
                plan = w.step("delivery-preflight")
                assert plan["ready"]
        check(w, tree, phase, receipt=receipt)
        count = len(w.server.calls)
        switch.touch(mode=0o600)
        check(w, tree, phase, late=True, receipt=receipt)
        if point == "review":
            halt(w, phase)
            assert len(list((w.root / "run/engineer-sessions").iterdir())) == 2
            assert (
                action(w, "delivery-preflight", 422)["error"]["code"]
                == "INDEPENDENT_REVIEW_INCOMPLETE"
            )
        elif point in ("preflight", "managed"):
            action(w, "delivery-preflight", 503)
            if point == "managed":
                with w.factory() as db:
                    report = db.get(m.Execution, w.run).data["reports"][-1]
                    assert report["browser_run"]["runner_mode"] == "playwright_chromium"
                    assert report["browser_run"]["finished_cleanly"]
                    picture = report["ac_results"][0]["sanitized_screenshots"][0]
                path = "/evidence-clean/" + picture
                original = w.objects[path]
                w.objects[path] = b"changed"
                refused(w)
                w.objects[path] = original
        elif point == "confirm":
            action(w, "deliveries/simulate", 503, **params(plan))
            with w.factory() as db:
                assert db.get(m.DecisionRow, plan["decision_id"]).status == "OPEN"
        else:
            reply = w.step("handover/return", change_summary="Checked without edits")
            assert reply["handover_status"] == "AVAILABLE"
            phase = "RETURNING"
            halt(w, phase)
        check(w, tree, phase, late=True, receipt=receipt)
        assert not w.server.writes and ("POST", "Git") not in w.server.calls[count:]
        assert renew(w)
        first = check(w, tree, phase, receipt=receipt)
        assert first["continuation"]["checkpoint"] == len(first["execution"])
        with w.factory() as db:
            audit = db.get(m.AuditRow, (ORG, first["continuation"]["operation_id"]))
            assert audit.action == "checkout-continued" and audit.record["run_id"] == w.run
            assert audit.task_id == w.path.split("/")[-1] and audit.project_id == PROJECT
        refused(w)  # no early refresh
        if point in ("review", "handover"):
            assert w.step("operations", action="RETRY")["status"] == "SUCCEEDED"
            if point == "handover":
                assert drive(w.node, w.run)
                run_test(w)
            assert drive(w.node, w.run)
            assert len(list((w.root / "run/engineer-sessions").iterdir())) == 3
        current = check(w, tree, "PREFLIGHT", receipt=receipt)
        assert current["continuation"] == first["continuation"]
        if point == "review":
            switch.write_text("2")
            check(w, tree, "PREFLIGHT", late=True, receipt=receipt)
            action(w, "delivery-preflight", 503)
            assert renew(w)
            second = check(w, tree, "PREFLIGHT", receipt=receipt)
            assert second["execution"] == current["execution"]
            assert second["continuation"]["operation_id"] != first["continuation"]["operation_id"]
            mutate(w, m.TaskRunRow, w.run, "workspace_snapshot", current, api=True)
            assert second["continuation"]["issued"] - first["continuation"]["issued"] >= 3601
            assert second["continuation"]["checkpoint"] > first["continuation"]["checkpoint"]
        finish(w, plan)
        if point == "managed":
            with w.factory.begin() as db:
                lease = db.get(m.TestServiceLeaseRow, report["lease_id"])
                lease.expires_at = m.utcnow() - suite.timedelta(seconds=1)
                lease.ready_at = lease.expires_at - suite.timedelta(hours=24)
            assert drive(w.node, "reap")
        assert ("POST", "Git") not in w.server.calls[count:]
        refused(w)


def test_plan_wait(home, monkeypatch):
    switch = setup(home, monkeypatch)
    with suite.business(home, monkeypatch) as w:
        tree = suite.submit(w)
        assert drive(w.node, w.run)
        assert w.get()["task"]["stage_label"] == "WAITING_PLAN"
        with w.factory() as db:
            r = db.get(m.TaskRunRow, w.run)
            old = r.workspace_snapshot
            assert old["heads"] == {REPO: lab.git(tree, "rev-parse", "HEAD")}
        n = len(w.server.calls)
        switch.touch(mode=0o600)
        w.post(*binding(w.get()), 202)
        dispatched(w, "DEVELOP")
        with w.factory() as db:
            r = db.get(m.TaskRunRow, w.run)
            new = r.workspace_snapshot
            assert new["heads"] == old["heads"] and new["binding"] == old["binding"]
            assert new["staged"]["issued"] - old["staged"]["issued"] > 3600
            assert new["staged"]["tag"] != old["staged"]["tag"]
            assert ("POST", "Git") not in w.server.calls[n:]
        assert drive(w.node, w.run) and drive(w.node, w.run)
        assert w.get("/execution")["phase"] == "WRITE_GRANT_MISSING"
        w.step("repo-write-grants", repo_keys=[REPO], reason="approved")
        assert drive(w.node, w.run)
        check(w, tree, "TEST", receipt=new)
        run_test(w)
        assert drive(w.node, w.run)
        check(w, tree, "PREFLIGHT", receipt=new)
        finish(w)


@pytest.mark.parametrize("late", [False, True])
def test_independent_review(home, monkeypatch, late):
    from orchestrail_v2.api.auth import COOKIE
    from orchestrail_v2.api import test_activity

    switch = setup(home, monkeypatch)
    with suite.business(home, monkeypatch) as w:
        tree = suite.develop(w)
        run_test(w)
        assert drive(w.node, w.run)
        receipt = check(w, tree, "PREFLIGHT")
        with w.factory.begin() as db:
            r = db.get(m.TaskRunRow, w.run)
            t = db.get(m.TaskRow, r.task_id)
            x = db.get(m.Execution, r.id)
            # Additional synthetic evidence through product capture; never edit test or review.
            key = test_activity.artifact(db, t, r, x.data, "A1", 1, b"password=hidden", True)
            copy = test_activity.artifact(db, t, r, x.data, "A1", 1, b"sanitized", False)
            reports = x.data["reports"]
            reviews = x.data["reviews"]
        assert (
            action(w, "delivery-preflight", 422)["error"]["code"] == "QUARANTINE_EVIDENCE_BLOCKED"
        )
        path = "/v2/quarantine/" + key
        with suite.login(w, "INDEPENDENT_SECURITY", suite.SECURITY) as security:
            headers = {"cookie": COOKIE + "=" + security.cookies.get(COOKIE, path="/v2")}
            result = w.review.get(path, headers=headers)
            assert result.status_code == 200 and result.json()["replacement_artifact_id"] == copy
            assert security.get(suite.ORIGIN + path + "?copy=true").status_code == 200
            if late:
                switch.touch(mode=0o600)
            check(w, tree, "PREFLIGHT", late=late, receipt=receipt)
            if late:
                refused(w)
            data = result.json()
            verify = dict(
                step_id=data["step_id"],
                tested_commits_hash=data["tested_commits_hash"],
                replacement_artifact_id=copy,
                passed=True,
                review_note="independently checked",
            )
            approval = suite.ORIGIN + path + "/verify-copy"
            assert w.client.post(approval, json=verify).status_code == 403
            if late:
                rejected = security.post(
                    approval,
                    json=dict(verify, passed=False),
                    headers={"Idempotency-Key": uuid4().hex},
                )
                assert rejected.status_code == 200 and not rejected.json()["verified"]
                refused(w)
                mutate(w, m.ArtifactRow, key, "sanitization_status", "REPLACED")
            response = security.post(
                approval, json=verify, headers={"Idempotency-Key": uuid4().hex}
            )
            assert response.status_code == 200 and response.json()["verified"]
            assert w.review.get(path, headers=headers).status_code == 404
        with w.factory() as db:
            assert db.get(m.ArtifactRow, key).sanitization_status == "REPLACED"
            ex = db.get(m.Execution, w.run)
            assert ex.data["reports"] == reports and ex.data["reviews"] == reviews
            assert {"quarantine-read", "quarantine-copy-read", "verify-copy"} <= set(
                db.scalars(
                    select(m.AuditRow.action).filter_by(task_id=t.id, actor_id=suite.SECURITY)
                )
            )
        if late:
            action(w, "delivery-preflight", 503)
            check(w, tree, "PREFLIGHT", late=True, receipt=receipt)
            clean_key = "/evidence-clean/" + copy
            saved = w.objects[clean_key]
            w.objects[clean_key] = b"other"
            refused(w)
            w.objects[clean_key] = saved
            assert renew(w)
            check(w, tree, "PREFLIGHT", receipt=receipt)
        finish(w)


@pytest.mark.parametrize("late", [False, True])
def test_real_quarantine(home, monkeypatch, late):
    from orchestrail_v2.api.auth import COOKIE

    switch = setup(home, monkeypatch)
    with suite.business(home, monkeypatch, fault="quarantine") as w:
        tree = suite.develop(w)
        assert drive(w.node, w.run)
        receipt = check(w, tree, "EVIDENCE_INCOMPLETE")
        with w.factory() as db:
            artifact = db.scalar(
                select(m.ArtifactRow).filter_by(run_id=w.run, sanitization_status="QUARANTINED")
            )
            assert artifact.kind == "COMMAND_LOG"
            key = artifact.id
        path = "/v2/quarantine/" + key
        with suite.login(w, "INDEPENDENT_SECURITY", suite.SECURITY) as security:
            headers = {"cookie": COOKIE + "=" + security.cookies.get(COOKIE, path="/v2")}
            detail = w.review.get(path, headers=headers)
            assert detail.status_code == 200 and detail.json()["replacement_artifact_id"] is None
            if late:
                switch.touch(mode=0o600)
            assert security.get(suite.ORIGIN + path + "?copy=true").status_code == 404
        assert (
            action(w, "delivery-preflight", 422)["error"]["code"] == "QUARANTINE_EVIDENCE_BLOCKED"
        )
        if late:
            refused(w)
        assert w.step("operations", action="RETRY")["status"] == "SUCCEEDED"
        if late:
            refused(w)
            halt(w, "TEST")
            check(w, tree, "TEST", late=True, receipt=receipt)
        else:
            assert drive(w.node, w.run)
            check(w, tree, "EVIDENCE_INCOMPLETE", receipt=receipt)
        with w.factory() as db:
            x = db.get(m.Execution, w.run)
            assert len(x.data["reports"]) == (1 if late else 2)
            assert all(
                row["outcome_category"] == "EVIDENCE_INCOMPLETE" for row in x.data["reports"]
            )
            assert db.get(m.ArtifactRow, key).sanitization_status == "QUARANTINED"
            assert not x.data["reviews"] and not w.server.writes


@pytest.mark.parametrize("late", [False, True])
def test_manual_real_edit(home, monkeypatch, late):
    switch = setup(home, monkeypatch)
    with suite.business(home, monkeypatch) as w:
        tree = suite.develop(w)
        original = check(w, tree, "TEST")
        first = lab.git(tree, "rev-parse", "HEAD")
        w.step("handover/request", 202, repo_keys=[REPO], reason="owner edit")
        assert drive(w.node, w.run)
        assert w.get("/execution")["phase"] == "OWNER_HANDOVER"
        edit = tree / "keep.txt"
        edit.write_text("manual addition")
        if late:
            switch.touch(mode=0o600)
            refused(w)
        result = w.step("handover/return", change_summary="Checked owner modification")
        assert result["handover_status"] == "AVAILABLE"
        if late:
            refused(w)
            halt(w, "RETURNING")
            assert (
                lab.git(tree, "rev-parse", "HEAD") == first
                and edit.read_text() == "manual addition"
            )
            assert lab.git(tree, "status", "--porcelain")
            with w.factory() as db:
                e = db.get(m.Execution, w.run)
                assert (
                    e.data["commits"] == {REPO: first}
                    and db.get(m.TaskRunRow, w.run).workspace_snapshot == original
                )
                assert not e.data["reports"] and not e.data["reviews"]
            assert not w.server.writes
        else:
            assert drive(w.node, w.run)
            assert w.get("/execution")["phase"] == "TEST"
            second = lab.git(tree, "rev-parse", "HEAD")
            assert second != first and lab.git(tree, "rev-parse", "HEAD^") == first
            run_test(w)
            switch.touch(mode=0o600)
            assert renew(w)
            assert drive(w.node, w.run)
            assert w.get("/execution")["phase"] == "PREFLIGHT"
            with w.factory() as db:
                r = db.get(m.TaskRunRow, w.run)
                ex = db.get(m.Execution, w.run)
                assert all(
                    r.workspace_snapshot[k] == original[k] for k in ("binding", "heads", "staged")
                )
                assert ex.data["heads"] == original["heads"]
                assert ex.data["manual_ranges"] == [dict(repo_key=REPO, base=first, head=second)]
                assert (
                    ex.data["commits"]
                    == ex.data["reports"][-1]["tested_commits_map"]
                    == ex.data["reviews"][-1]["reviewed_commits_map"]
                    == {REPO: second}
                )
            finish(w)


def test_unauthorized_after_dev(home, monkeypatch):
    from test_generic_repo_workspace import seed

    switch = setup(home, monkeypatch)
    with suite.business(home, monkeypatch) as w:
        tree = suite.develop(w)
        run_test(w)
        snap = check(w, tree, "REVIEW")
        n = len(w.server.calls)
        first = lab.git(tree, "rev-parse", "HEAD")
        seed(tree, "commit", "--allow-empty", "-m", "unapproved")
        changed = lab.git(tree, "rev-parse", "HEAD")
        assert changed != first
        with w.factory() as db:
            r = db.get(m.TaskRunRow, w.run)
            t = db.get(m.TaskRow, r.task_id)
            p = db.get(m.ProjectRow, t.project_id)
            x = db.get(m.Execution, w.run)
            assert r.workspace_snapshot == snap and x.data["commits"] == {REPO: first}
            assert staging.time.time() - snap["staged"]["issued"] < 3600
            with pytest.raises(HTTPException) as err:
                staging.verify(t, p, r, x.data["commits"])
            assert (
                err.value.status_code == 503
                and err.value.detail["details"]["reason"] == "INVALID_HANDOFF"
            )
        switch.touch(mode=0o600)
        refused(w)
        halt(w, "REVIEW")
        assert lab.git(tree, "rev-parse", "HEAD") == changed and not w.server.writes
        assert ("POST", "Git") not in w.server.calls[n:]


def mutate(w, model, key, field, value, *, api=False):
    """One injected fault in this disposable database. The operator must leave it untouched."""
    with w.admin.begin() as db:
        row = db.get(model, key)
        old = getattr(row, field)
        setattr(row, field, value)
    try:
        refused(w)
        if api:
            action(w, "delivery-preflight", 503)
    finally:
        with w.admin.begin() as db:
            row = db.get(model, key)
            if getattr(row, field) != value:
                pytest.fail("renewal changed rejected state", pytrace=False)
            setattr(row, field, old)


def test_control_checks_provenance_and_existing_evidence(home, monkeypatch):
    import m2
    import m2_runtime
    from copy import deepcopy
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    switch = setup(home, monkeypatch)
    with suite.business(home, monkeypatch) as w:
        tree = suite.develop(w)
        run_test(w)
        assert drive(w.node, w.run)
        snap = check(w, tree, "PREFLIGHT")
        n = len(w.server.calls)
        switch.touch(mode=0o600)
        with w.factory() as db:
            r = db.get(m.TaskRunRow, w.run)
            t = db.get(m.TaskRow, r.task_id)
            p = db.get(m.ProjectRow, PROJECT)
            v = db.get(m.TaskRevisionRow, r.revision_id)
            x = db.get(m.Execution, w.run)
            data = x.data
            task = t.id
            grant = db.scalars(select(m.RepoWriteGrantRow).filter_by(revision_id=v.id)).one().id
            db.info["scope"] = m2_runtime.Scope(w.root, "node")
            assert not staging.extend(db, t, p, r, v, x, "REVIEW", Ed25519PrivateKey.generate())
            assert r.workspace_snapshot == snap

        for missing in ("staged", "execution"):
            mutate(
                w,
                m.TaskRunRow,
                w.run,
                "workspace_snapshot",
                {k: v for k, v in snap.items() if k != missing},
            )
        for field in ("heads", "binding", "staged", "execution"):
            bad = deepcopy(snap)
            if field == "staged":
                bad[field]["tag"] = "0" * 64
            if field == "heads":
                bad[field] = data["commits"]
            if field == "binding":
                bad[field] = "other"
            if field == "execution":
                bad[field][0]["usage"] = uuid4().hex
            mutate(w, m.TaskRunRow, w.run, "workspace_snapshot", bad)
        for field in ("reports", "reviews", "commits", "keys", "target_branches"):
            bad = deepcopy(data)
            if field == "reports":
                bad[field][-1]["tested_commits_map"] = snap["heads"]
            if field == "reviews":
                bad[field][-1]["refs"][2] = "0" * 64
            if field == "commits":
                bad[field] = snap["heads"]
            if field == "keys":
                bad[field].append("unapproved")
            if field == "target_branches":
                bad[field][REPO] = "other"
            mutate(w, m.Execution, w.run, "data", bad)
        mutate(w, m.Execution, w.run, "phase", "TEST")
        mutate(w, m.TaskRunRow, w.run, "approved_plan_id", uuid4().hex)
        mutate(w, m.TaskRow, task, "active_run_id", uuid4().hex)
        mutate(w, m.UserAccessRow, (OWNER, task), "revoked", True)
        mutate(w, m.RepoWriteGrantRow, grant, "revoked_at", m.utcnow())
        for entry in (snap["execution"][0], snap["execution"][-1]):
            mutate(w, m.Usage, entry["usage"], "status", "FAILED")
        artifact = data["reports"][-1]["command_steps"][0]["log_artifact_id"]
        key = "/evidence-clean/" + artifact
        raw = w.objects[key]
        w.objects[key] = b"replaced log"
        refused(w)
        w.objects[key] = raw

        # A different signature key cannot take over an existing run.
        key_path = w.root / "private/infra/renewal.key"
        assert key_path.stat().st_mode & 0o777 == 0o600
        private = key_path.read_bytes()
        key_path.write_bytes(Ed25519PrivateKey.generate().private_bytes_raw())
        refused(w)
        key_path.write_bytes(private)
        assert check(w, tree, "PREFLIGHT", late=True) == snap
        assert renew(w)
        signed = check(w, tree, "PREFLIGHT", receipt=snap)
        # Removing an issued lease must not re-open the first extension path.
        mutate(w, m.TaskRunRow, w.run, "workspace_snapshot", snap, api=True)
        for field in ("signature", "issued", "checkpoint"):
            proof = deepcopy(signed["continuation"])
            if field == "signature":
                proof[field] = "0" * 128
            elif field == "issued":
                proof[field] += 10
            else:
                proof[field] = 1
            mutate(
                w,
                m.TaskRunRow,
                w.run,
                "workspace_snapshot",
                dict(signed, continuation=proof),
                api=True,
            )
        with monkeypatch.context() as scoped:
            stamp = signed["continuation"]["issued"]
            scoped.setattr(staging, "time", Stub(time=lambda: stamp + 3600))
            check(w, tree, "PREFLIGHT")
            refused(w)
            scoped.setattr(staging, "time", Stub(time=lambda: stamp + 3601))
            check(w, tree, "PREFLIGHT", late=True)
        assert m2.operate(w.root, ["revoke"], answers(w.run, "REVOKE"))
        action(w, "delivery-preflight", 503)
        switch.write_text("2")
        refused(w)
        with w.factory() as db:
            assert db.get(m.TaskRunRow, w.run).workspace_snapshot == signed
            assert not db.scalar(select(m.DeliveryRow.id).filter_by(run_id=w.run))
        assert ("POST", "Git") not in w.server.calls[n:] and not w.server.writes


def test_dirty_and_new_remote_are_never_repaired(home, monkeypatch):
    from test_m2_fixes import advance
    from test_generic_repo_workspace import seed

    switch = setup(home, monkeypatch)
    with suite.business(home, monkeypatch) as w:
        tree = suite.develop(w)
        snap = check(w, tree, "TEST")
        head = lab.git(tree, "rev-parse", "HEAD")
        n = len(w.server.calls)
        switch.touch(mode=0o600)
        for mode in ("untracked", "ignored", "hidden", "staged"):
            item = tree / ("extra.txt" if mode in ("untracked", "ignored") else "a.txt")
            before = item.read_bytes() if item.exists() else None
            item.write_bytes(b"preserve")
            if mode == "staged":
                seed(tree, "add", "a.txt")
            if mode == "hidden":
                seed(tree, "update-index", "--assume-unchanged", "a.txt")
            if mode == "ignored":
                (w.server.root / "ignore").write_text("extra.txt")
                seed(tree, "config", "core.excludesFile", str(w.server.root / "ignore"))
            refused(w)
            assert item.read_bytes() == b"preserve" and lab.git(tree, "rev-parse", "HEAD") == head
            if mode == "hidden":
                seed(tree, "update-index", "--no-assume-unchanged", "a.txt")
            if mode == "staged":
                assert lab.git(tree, "show", ":a.txt") == "preserve"
            if before is None:
                item.unlink()
            else:
                item.write_bytes(before)
            if mode == "staged":
                seed(tree, "add", "a.txt")
        assert check(w, tree, "TEST", late=True) == snap
        advance(w.server)
        refused(w)
        assert check(w, tree, "TEST", late=True) == snap
        halt(w, "TEST")
        assert ("POST", "Git") not in w.server.calls[n:] and not w.server.writes
