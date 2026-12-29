import json
from pathlib import Path

import pytest
from sqlalchemy import select

from orchestrail_v2.api import lab, engine
from orchestrail_v2.browser import ego_lite as ego, port
from orchestrail_v2.browser.stub import fixture_png
from orchestrail_v2.node.registry import EGO, STUB, PLAY
from orchestrail_v2.persistence import models as m
from test_wave1 import SUBMIT, CREATE, binding, create, detail, send, api as wave
from test_wave2 import isolated as isolated

api = wave
USER = {"X-Actor-Id": "wang"}


def policy(factory):
    with factory.begin() as db:
        p = db.get(m.ProjectRow, "mall-core")
        p.admission = dict(p.admission, allowed_browser_runners=[PLAY, EGO, STUB])


def begin(api, runner):
    factory = api.app.state.session_factory
    policy(factory)
    path = create(api, browser_runner=runner)
    assert detail(api, path)["revision"]["browser_runner"] == runner
    run = send(
        api, path + "/revisions", dict(SUBMIT, browser_runner=runner), status=202
    )["run_id"]
    engine.tick(factory)
    send(api, *binding(detail(api, path)), status=202)
    engine.tick(factory)
    engine.tick(factory)
    view = detail(api, path + "/execution")
    send(
        api,
        path + "/repo-write-grants",
        dict(
            expected_state_version=view["state_version"],
            repo_keys=list(lab.FILES),
            reason="test",
        ),
    )
    engine.tick(factory)
    assert detail(api, path + "/execution")["phase"] == "TEST"
    return factory, path, run


def test_selection_and_invalid_profile(api):
    factory = api.app.state.session_factory
    for fields in (
        dict(browser_runner=EGO),
        dict(browser_runner="untrusted"),
        dict(browser_profile_policy="NAMED_TEST_PROFILE"),
    ):
        bad = send(api, "tasks", dict(CREATE, **fields), status=422)["error"]
        assert bad["code"] == "BROWSER_RUNNER_NOT_ALLOWED"
        assert (
            not bad["retryable"] and bad["details"]["counts_against_fix_limit"] is False
        )
    path = create(api)
    policy(factory)
    send(api, path, dict(expected_state_version=1, browser_runner=EGO), method="PATCH")
    info = detail(api, path)["current_revision"]
    assert (
        info["browser_runner"] == EGO
        and info["browser_profile_policy"] == "ISOLATED_EPHEMERAL"
    )
    bad = send(
        api,
        path + "/revisions",
        dict(
            SUBMIT,
            expected_state_version=2,
            browser_runner=EGO,
            browser_profile_policy="NAMED_TEST_PROFILE",
        ),
        status=422,
    )["error"]
    assert (
        bad["code"] == "BROWSER_RUNNER_NOT_ALLOWED"
        and not bad["details"]["counts_against_fix_limit"]
    )
    with factory() as db:
        v = db.get(m.TaskRevisionRow, info["id"])
        assert not v.fix_rounds_used and v.browser_runner == EGO
        t = db.get(m.TaskRow, v.task_id)
        assert (
            t.browser_runner == v.browser_runner
            and t.state_version == 2
            and not t.active_run_id
        )


@pytest.mark.parametrize(
    "fault,http",
    [
        ("EGO_LITE_UNAVAILABLE", 503),
        (ego.TAKEOVER, 409),
        (ego.LOCKED, 409),
    ],
)
def test_interrupted_no_replay_and_handback(api, monkeypatch, tmp_path, fault, http):
    calls = []
    inst = ego.Installation(Path("/isolated/ego-browser"), tmp_path, tmp_path, "test-1")
    monkeypatch.setattr(ego, "verified", lambda: inst)
    monkeypatch.setattr(lab, "probe", lambda url: pytest.fail("silent fallback"))

    def invoke(self, action, script):
        calls.append(script)
        p = json.loads(script.splitlines()[0].split(" = ", 1)[1][:-1])
        assert p["profileId"] == "test-1"
        if len(calls) == 1:
            raise port.BrowserBlock(fault)
        if "task.finish(" in script:
            return "OT:FINISHED"
        Path(p["path"]).write_bytes(fixture_png(True))
        return "OT:RESULT:paid"

    monkeypatch.setattr(ego.Installation, "invoke", invoke)
    factory, path, run = begin(api, EGO)
    for _ in range(4):
        engine.tick(factory)
    assert len(calls) == 1
    view = detail(api, path + "/execution")
    assert view["phase"] == "ENV_INTERRUPTED" and "RETRY" in view["available_actions"]
    err = view["last_browser_error"]
    assert (
        err["code"] == fault
        and err["auto_retry_suppressed"]
        and not err["counts_against_fix_limit"]
    )
    assert (
        err["task_space_name"] == "orchestrail-" + run + "-r1"
        and err["interrupted_ac_id"] == "A1"
    )
    res = api.get(path + "/execution?raise_on_block=true", headers=USER)
    assert res.status_code == http and res.json()["error"]["code"] == fault
    assert not res.json()["error"]["details"]["counts_against_fix_limit"]
    with factory() as db:
        row = db.get(m.TaskRunRow, run)
        assert (
            row.browser_runner == EGO
            and row.browser_profile_policy == "ISOLATED_EPHEMERAL"
        )
        assert row.last_browser_error["code"] == fault
        assert db.get(m.TaskRevisionRow, row.revision_id).fix_rounds_used == 0
    body = dict(
        expected_state_version=view["state_version"], action="RETRY", reason="交回"
    )
    send(api, path + "/operations", body, user="li", status=403)
    assert len(calls) == 1
    ack = send(api, path + "/operations", body, key="resume")
    assert send(api, path + "/operations", body, key="resume") == ack
    engine.tick(factory)
    assert len(calls) == 3 and "await task.finish({ keep: [] })" in calls[2]
    assert all(err["task_space_name"] in call for call in calls)
    first, again = [
        json.loads(call.splitlines()[0].split(" = ", 1)[1][:-1]) for call in calls[:2]
    ]
    assert again["resume"] == again["reconnect"] == (fault == ego.TAKEOVER)
    if fault == ego.TAKEOVER:
        assert first["url"] == again["url"]
        assert not lab.SERVERS
    assert detail(api, path + "/execution")["phase"] == "REVIEW"
    reports = detail(api, path + "/test-reports")
    assert reports["fix_rounds_used"] == 0
    assert [r["outcome_category"] for r in reports["rounds"]] == [
        "ENV_INTERRUPTED",
        "PASS",
    ]
    assert reports["rounds"][-1]["browser_run"]["finished_cleanly"]


def test_stub_and_quarantine(api, monkeypatch, caplog):
    factory, path, run = begin(api, STUB)
    engine.tick(factory)
    reports = detail(api, path + "/test-reports")
    first = reports["rounds"][0]
    assert (
        first["browser_run"]["runner_mode"] == STUB
        and first["browser_run"]["runner_version"] == "offline"
    )
    assert first["browser_run"]["sanitized_screenshot_count"] == 2
    clean = first["ac_results"][0]["sanitized_screenshots"][0]["id"]
    shot = api.get("evidence/" + clean, headers=USER)
    assert shot.status_code == 200 and shot.content == fixture_png(True)
    assert (
        shot.headers["cache-control"] == "no-store"
        and shot.headers["content-type"] == "image/png"
    )
    assert api.get("evidence/" + clean, headers={"X-Actor-Id": "li"}).status_code == 403

    _, path, run = begin(api, PLAY)
    marker = "glpat-" + "test-opaque"
    secret = (marker + " sk-test-synthetic 13800138000 order_id=123456789").encode()
    monkeypatch.setattr(
        lab, "probe", lambda url: (True, secret, fixture_png(True) + secret)
    )
    engine.tick(factory)
    reports = detail(api, path + "/test-reports")
    record = reports["rounds"][-1]
    assert (
        reports["fix_rounds_used"] == 0
        and record["outcome_category"] == "EVIDENCE_INCOMPLETE"
    )
    assert (
        record["browser_run"]["quarantined_count"] == 4
        and not record["browser_run"]["sanitized_screenshot_count"]
    )
    assert all(not ac["sanitized_screenshots"] for ac in record["ac_results"])
    with factory() as db:
        artifacts = db.scalars(select(m.ArtifactRow).filter_by(run_id=run)).all()
        assert len(artifacts) == 4
        for row in artifacts:
            assert (
                row.storage_bucket == "evidence-quarantine"
                and row.sanitization_status == "QUARANTINED"
            )
            assert api.get("evidence/" + row.id, headers=USER).status_code == 404
            assert api.get("quarantine/" + row.id, headers=USER).status_code == 403
            review = api.get("quarantine/" + row.id, headers={"X-Actor-Id": "security"})
            assert review.status_code == 200 and marker not in review.text
            stored = lab.blob(row.storage_bucket, row.object_key)
            assert marker.encode() not in stored and not stored.startswith(b"\x89PNG")
        for cls in (
            m.ArtifactRow,
            m.AuditRow,
            m.OperationRow,
            m.Execution,
            m.TaskTimelineEventRow,
        ):
            assert all(marker not in str(vars(row)) for row in db.scalars(select(cls)))
    assert marker not in str(reports) + str(detail(api, path)) + caplog.text
    assert marker not in api.get(path + "/events?follow=false", headers=USER).text


def test_explicit_driver_change_and_offline_stub_only(api, monkeypatch):
    factory = api.app.state.session_factory
    policy(factory)
    path = create(api, browser_runner=EGO)
    send(
        api,
        path,
        dict(
            expected_state_version=1, browser_runner=PLAY, browser_profile_policy=None
        ),
        method="PATCH",
    )
    view = detail(api, path)["revision"]
    assert view["browser_runner"] == PLAY and view["browser_profile_policy"] is None
    monkeypatch.setenv("ORCHESTRAIL_DISPATCH_MODE", "TEMPORAL")
    res = send(
        api,
        path + "/revisions",
        dict(SUBMIT, expected_state_version=2, browser_runner=STUB),
        status=422,
    )
    assert res["error"]["code"] == "BROWSER_RUNNER_NOT_ALLOWED"
    assert not res["error"]["details"]["counts_against_fix_limit"]
    assert not detail(api, path)["revision"]["fix_rounds_used"]
