"""Real transports, synthetic data only. Never use ambient deployment credentials."""

import json
import os
from threading import Thread, Event
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select
from fastapi import HTTPException
from orchestrail_v2.api import engine as e, lab, outbox
from orchestrail_v2.ai import port
from orchestrail_v2.persistence import models as m
from test_wave2 import Run, api as wave, isolated as sandbox
from test_wave1 import create, send, detail, SUBMIT

api = wave
isolated = sandbox
KEY = "sk-test-secret-99887766"
TOKEN = "glpat-test-secret-112233"
ADAPTER = """#!/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python
import json,os,sys,socket
assert not any(k.startswith("ORCHESTRAIL") for k in os.environ)
assert os.environ["GIT_ALLOW_PROTOCOL"]==""
for forbidden in (lambda:open("escape","w"),lambda:open("/etc/hosts"),lambda:socket.create_connection(("127.0.0.1",1))):
    try:
        forbidden()
    except PermissionError:
        continue
    raise AssertionError
if "--version" in sys.argv:
    print("fixture-1")
    sys.exit()
"""


def proposal(payload):
    assert payload["response_format"]["json_schema"]["strict"]
    assert len(payload["messages"]) == 2
    c = json.loads(payload["messages"][1]["content"])
    if "criteria" in c:
        return dict(
            plan_summary="Set paid",
            repo_changes=[dict(repo_key=k, summary="paid") for k in c["repos"]],
            testcases=[
                dict(
                    id=a["id"],
                    ac_id=a["id"],
                    title="paid",
                    steps=["GET"],
                    expected_result="paid",
                )
                for a in c["criteria"]
            ],
        )
    if "files" in c:
        assert set(c["files"]) == {"order-api", "shop-web"}
        return dict(
            files=[
                dict(
                    repo_key=k,
                    path=f["path"],
                    content=f["content"].replace("pending", "paid"),
                )
                for k, f in c["files"].items()
            ]
        )
    assert "files" not in c and "plan" in c and "testcases" in c
    assert all("paid" in d for d in c["diffs"].values())
    return dict(
        verdict="PASS",
        reviewed_commits_map=c["report"]["tested_commits_map"],
        covers_manual_changes=True,
        blocking_issues=[],
        advisory_notes=[],
        objection_resolutions=[],
    )


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for k in os.environ:
        if k.startswith("ORCHESTRAIL_AI_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("ORCHESTRAIL_AI_MODEL", "local")
    monkeypatch.setenv("ORCHESTRAIL_AI_API_KEY", KEY)
    monkeypatch.setenv("ORCHESTRAIL_GIT_TOKEN", TOKEN)


@pytest.fixture
def gateway(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        calls = []
        status = 200
        usage = dict(prompt_tokens=120, completion_tokens=30)
        answer = staticmethod(proposal)

        def log_message(self, *args):
            pass

        def respond(self, data):
            self.send_response(self.status)
            if self.status == 429:
                self.send_header("Retry-After", "0")
            self.end_headers()
            try:
                self.wfile.write(json.dumps(data).encode())
            except BrokenPipeError:
                pass

        def do_GET(self):
            assert self.path == "/v1/models"
            self.respond(dict(data=[dict(id="local"), dict(id="independent")]))

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            assert self.headers["Authorization"] == "Bearer " + KEY
            data = self.rfile.read(int(self.headers["Content-Length"]))
            assert KEY.encode() not in data and TOKEN.encode() not in data
            payload = json.loads(data)
            self.calls.append(payload)
            result = type(self).answer(payload) if self.status == 200 else TOKEN
            self.respond(
                dict(
                    choices=[dict(message=dict(content=json.dumps(result) if result else "{"))],
                    usage=self.usage,
                )
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("ORCHESTRAIL_AI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    try:
        yield Handler
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def adapter(tmp_path, monkeypatch):
    import inspect

    p = tmp_path / "adapter"
    p.write_text(
        ADAPTER
        + inspect.getsource(proposal)
        + "\nprint(json.dumps(dict(output=proposal(json.load(sys.stdin)),usage=dict(prompt_tokens=120,completion_tokens=30))))"
    )
    p.chmod(0o700)
    monkeypatch.setenv("ORCHESTRAIL_AI_CLI", str(p))
    return p


@pytest.mark.parametrize("driver", ["openai_compat", "cli_agent"])
def test_loop(api, gateway, driver, monkeypatch, tmp_path):
    monkeypatch.setenv("ORCHESTRAIL_AI_EXECUTOR", driver)
    if driver == "cli_agent":
        adapter(tmp_path, monkeypatch)
    else:
        monkeypatch.setenv("ORCHESTRAIL_AI_REVIEWER_MODEL", "independent")
    probe = api.get("admin/infra-readiness", headers={"X-Actor-Id": "audit"}).json()["components"][
        "ai_executor"
    ]
    assert probe["status"] == "READY" and probe["mode"] == driver.upper() and not gateway.calls
    a = Run(api)
    a.tick(2)
    assert a.view()["phase"] == "PREFLIGHT", a.view()
    a.confirm()
    v = a.view()
    assert v["token_usage"]["total_tokens"] == 450
    assert len(v["sanitized_trace_steps"]) == 3
    review = detail(api, a.path + "/reviews")[0]
    assert review["heterogeneous_model"] == (driver == "openai_compat")
    if driver == "cli_agent":
        assert "同模型独立会话" in review["reviewer_identity"]
    stream = api.get(a.path + "/events?follow=false", headers={"X-Actor-Id": "wang"}).text
    assert "id: ai-" in stream and "event: ai_execution_updated" in stream
    for chunk in stream.split("\n\n"):
        if "ai_execution_updated" in chunk:
            assert set(json.loads(chunk.split("data: ")[1])) == {
                "task_id",
                "run_id",
                "phase",
                "executor_mode",
                "role_profile",
                "status",
                "step_no",
                "state_version",
            }
    frames = stream.strip().split("\n\n")
    i = next(i for i, f in enumerate(frames) if f.startswith("id: ai-"))
    cursor = frames[i - 1].splitlines()[0].split(": ")[1]
    assert cursor.isdigit()
    replay = api.get(
        a.path + "/events?follow=false", headers={"X-Actor-Id": "wang", "Last-Event-ID": cursor}
    ).text
    assert replay.strip().split("\n\n") == frames[i:]
    assert api.get("health").json()["ai_executor_mode"] == driver
    assert set(probe) == {"status", "mode", "summary", "checked_at"}
    assert v["executor_mode"] == driver and v["role_profile"] == port.REVIEW
    assert set(v["token_usage"]) == {
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "cached_tokens",
    }
    assert set(v["ai_budget"]) == {
        "status",
        "spent_usd",
        "soft_limit_usd",
        "hard_limit_usd",
        "override_extra_usd",
        "projected_next_usd",
        "cost_estimated",
    }
    assert v["cost_usd"] == "0.006300" and v["last_ai_error"] is None
    assert review["isolated_session_id"] and review["cost_estimated"]
    task = detail(api, a.path)
    assert task["plan_versions"][-1]["cost_estimated"]
    assert task["plan_versions"][-1]["model_id"] == "local"
    assert task["runs"][0]["total_tokens"] == 450
    with a.factory() as db:
        audit = [
            vars(row)
            for cls in (m.Usage, m.AuditRow, m.TaskTimelineEventRow, m.Execution)
            for row in db.scalars(select(cls))
        ]
        for secret in (KEY, TOKEN):
            assert secret not in str([probe, stream, task, audit, v, review])

    with a.factory.begin() as db:
        db.get(m.UserAccessRow, ("wang", a.path.split("/")[-1])).revoked = True
    for suffix in ("", "/execution", "/reviews", "/events?follow=false"):
        for actor, code in (("li", "OWNER_ONLY_FORBIDDEN"), ("wang", "PERMISSION_REVOKED")):
            response = api.get(a.path + suffix, headers={"X-Actor-Id": actor})
            assert response.status_code == 403 and response.json()["error"]["code"] == code
            assert "ai_execution_updated" not in response.text


def start(api):
    path = create(api)
    r = send(api, path + "/revisions", SUBMIT, status=202)
    return path, r, api.app.state.session_factory


def test_claim(api, gateway, monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_AI_EXECUTOR", "openai_compat")
    path, r, factory = start(api)
    entered, release = Event(), Event()

    def blocked(payload):
        entered.set()
        release.wait(5)
        return proposal(payload)

    gateway.answer = blocked
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(outbox.drain, factory)
        assert entered.wait(3)
        outbox.drain(factory)
        send(
            api,
            path + "/operations",
            dict(action="CANCEL", expected_state_version=r["state_version"]),
        )
        release.set()
        with pytest.raises(HTTPException) as exc:
            future.result()
        assert exc.value.detail["code"] == port.FENCE
    assert len(gateway.calls) == 1
    with factory() as db:
        assert not db.scalar(select(m.DecisionRow).filter_by(run_id=r["run_id"]))
        assert not db.scalar(select(m.PlanVersionRow).filter_by(run_id=r["run_id"]))
        assert db.scalar(select(m.Usage).filter_by(run_id=r["run_id"])).cost_usd > 0


@pytest.mark.parametrize("hard", [False, True])
def test_budget(api, gateway, monkeypatch, hard):
    monkeypatch.setenv("ORCHESTRAIL_AI_EXECUTOR", "openai_compat")
    path, r, factory = start(api)
    with factory.begin() as db:
        p = db.get(m.ProjectRow, "mall-core")
        p.admission = dict(p.admission or {}, soft_limit="0.01", hard_limit="0.02" if hard else "3")
    outbox.drain(factory)

    def retry(status):
        return send(
            api,
            path + "/operations",
            dict(
                action="RETRY",
                expected_state_version=detail(api, path + "/execution")["state_version"],
            ),
            status=status,
        )

    assert not gateway.calls
    error = retry(422 if hard else 428)["error"]
    assert error["code"] == (port.HARD if hard else port.SOFT)
    assert not error["retryable"] and not error["details"]["counts_against_fix_limit"]
    if not hard:
        assert error["details"]["trigger_stage"] == "RUNTIME"
    assert "RETRY" not in detail(api, path + "/execution")["available_actions"]
    send(
        api,
        "admin/budget-overrides",
        dict(
            task_id=path.split("/")[-1],
            revision_id=r["revision_id"],
            extra_amount_limit="1.00",
            expires_at=(m.utcnow() + timedelta(hours=1)).isoformat(),
            reason="approved",
        ),
        "manager",
        status=422 if hard else 200,
    )
    outbox.drain(factory)
    assert not gateway.calls
    if not hard:
        retry(200)
        outbox.drain(factory)
        assert len(gateway.calls) == 1 and detail(api, path)["open_decisions"]


@pytest.mark.parametrize(
    "failure",
    [
        429,
        503,
        "json",
        "timeout",
        "escape",
        "secret",
        "before_write",
        "commit",
        "second",
    ],
)
def test_fix_barriers(api, gateway, monkeypatch, failure):
    a = Run(api)
    files = a.handover()
    for f in files.values():
        f.write_text(f.read_text().replace("paid", "pending"))
    a.post("handover/return", change_summary="manual")
    monkeypatch.setattr(lab, "probe", lambda url: (False, b"bad", b"clean"))
    a.tick(2)
    assert a.view()["phase"] == "FIX"
    before = lab.snapshot(a.id, lab.FILES)
    monkeypatch.setenv("ORCHESTRAIL_AI_CODER_EXECUTOR", "openai_compat")
    code = port.INVALID
    if failure in (429, 503):
        gateway.status = failure
        code = port.RATE if failure == 429 else port.UNAVAILABLE
    elif failure == "json":
        gateway.answer = lambda payload: None
    elif failure == "timeout":
        monkeypatch.setattr(port.CoderProfile, "timeout", 0.15)

        def timeout(payload):
            Event().wait(0.4)
            return proposal(payload)

        gateway.answer = timeout
        code = port.UNAVAILABLE
    elif failure in ("escape", "secret"):

        def bad(payload):
            doc = proposal(payload)
            doc["files"][0].update(
                dict(path="../mall-gateway") if failure == "escape" else dict(content=KEY)
            )
            return doc

        gateway.answer = bad
    else:
        code = port.FENCE
        original = e.guard

        def guard(db, t, p, r, x, token, key):
            if gateway.calls and (
                failure == "before_write"
                or "paid" in files[key].read_text()
                and (failure == "commit" or key == "shop-web")
            ):
                raise HTTPException(409, dict(code=port.FENCE))
            original(db, t, p, r, x, token, key)

        monkeypatch.setattr(e, "guard", guard)
    with pytest.raises(HTTPException) as exc:
        e.step(a.factory, a.id)
    assert (
        exc.value.status_code
        == {port.FENCE: 409, port.RATE: 429, port.INVALID: 422, port.UNAVAILABLE: 503}[code]
    )
    assert (
        exc.value.detail["code"] == code
        and not exc.value.detail["details"]["counts_against_fix_limit"]
    )
    assert exc.value.detail["retryable"] == (code != port.FENCE)
    assert TOKEN not in str(exc.value.detail) and KEY not in str(exc.value.detail)
    if code == port.INVALID:
        assert 1 <= len(a.view()["last_ai_error"]["validation_errors"]) <= 5
    if code == port.FENCE:
        assert exc.value.detail["details"]["business_code_writes"] == 0
    error = a.view()["last_ai_error"]
    assert error["code"] == code and not error["counts_against_fix_limit"]
    assert before == lab.snapshot(a.id, lab.FILES)
    assert all("pending" in f.read_text() for f in files.values())
    assert detail(api, a.path + "/test-reports")["fix_rounds_used"] == 0
    with a.factory() as db:
        assert not db.scalar(select(m.FixRoundRow).filter_by(run_id=a.id))
    if failure == 429:
        assert len(gateway.calls) == 3
        gateway.status = 200
        a.post("operations", action="RETRY")
        a.tick()
        assert a.view()["phase"] == "TEST"
        assert detail(api, a.path + "/test-reports")["fix_rounds_used"] == 1


def test_manual_review(api, gateway, monkeypatch):
    a = Run(api)
    f = a.handover()["shop-web"]
    f.write_text(f.read_text() + "<!-- manual edit -->")
    a.post("handover/return", change_summary="manual")
    monkeypatch.setenv("ORCHESTRAIL_AI_REVIEWER_EXECUTOR", "openai_compat")

    def omitted(payload):
        c = json.loads(payload["messages"][1]["content"])
        assert "manual edit" in c["diffs"]["shop-web"] and "shop-web" in c["manual"]
        return dict(proposal(payload), covers_manual_changes=False)

    gateway.answer = omitted
    a.tick(3)
    assert a.view()["last_ai_error"]["code"] == port.INVALID
    assert not detail(api, a.path + "/reviews")
    gateway.answer = proposal
    a.post("operations", action="RETRY")
    a.tick()
    assert detail(api, a.path + "/reviews")[0]["covers_manual_changes"]


@pytest.mark.parametrize("missing", [False, True])
def test_unbilled_requires_usage(api, gateway, monkeypatch, missing):
    monkeypatch.setenv("ORCHESTRAIL_AI_EXECUTOR", "openai_compat")
    monkeypatch.setenv("ORCHESTRAIL_AI_PRICES", '{"local":[0,0]}')
    if missing:
        gateway.usage = None
        path, _, factory = start(api)
        outbox.drain(factory)
        assert len(gateway.calls) == 1
        with factory() as db:
            row = db.scalar(select(m.Usage).where(m.Usage.task_id == path.split("/")[-1]))
            assert row.error_code == port.INVALID and row.status == "PAUSED"
        return
    run = Run(api)
    run.tick(2)
    run.confirm()
    view = run.view()
    assert view["cost_usd"] == "0"
    assert view["token_usage"]["total_tokens"] == 450
    assert not view["ai_budget"]["cost_estimated"]
