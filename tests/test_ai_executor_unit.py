from datetime import timedelta
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import pytest
from sqlalchemy import select

from orchestrail_v2.ai import port, ledger
from orchestrail_v2.ai.drivers.live import Failure, cli
from orchestrail_v2.ai.redaction import clean, SENSITIVE
from orchestrail_v2.api import outbox
from orchestrail_v2.persistence import models as m
from test_ai_executor_contract import (
    no_keys as no_keys,
    isolated as isolated,
    api as wave,
    gateway as http_fixture,
    start,
    adapter,
    KEY,
    TOKEN,
)
from test_wave1 import detail, send

api = wave
gateway = http_fixture


def test_compatibility():
    current = json.loads(Path("contracts/openapi.json").read_text())
    old = json.loads(subprocess.check_output(["git", "show", "539c04b:contracts/openapi.json"]))
    assert len(old["paths"]) == 56 and current["paths"].keys() == old["paths"].keys() | {
        "/v2/internal/nodes/register", "/v2/internal/nodes/heartbeat",
        "/v2/internal/nodes/{node_id}/heartbeat", "/v2/admin/execution-nodes",
        "/v2/admin/execution-nodes/{node_id}/drain",
        "/v2/projects", "/v2/tasks/{task_id}/command-logs/{artifact_id}",
        "/v2/admin/projects",
        "/v2/admin/projects/{project_id}",
        "/v2/admin/projects/{project_id}/credentials/rotate",
        "/v2/admin/projects/{project_id}/verify",
        "/v2/admin/projects/{project_id}/remote-inspect",
        "/v2/admin/projects/_draft/remote-inspect",
        "/v2/admin/projects/{project_id}/lifecycle",
    }
    for name, schema in old["components"]["schemas"].items():
        now = current["components"]["schemas"][name]
        assert set(schema.get("required", [])) == set(now.get("required", [])), name
        assert schema.get("properties", {}).keys() <= now.get("properties", {}).keys()
    for path, methods in old["paths"].items():
        for verb, method in methods.items():
            assert current["paths"][path][verb].get("requestBody") == method.get("requestBody")
    codes = current["components"]["schemas"]["Error"]["properties"]["code"]["enum"]
    for code in (port.UNAVAILABLE, port.RATE, port.INVALID, port.HARD, port.FENCE, port.SOFT):
        assert code in codes and any(code in values for values in current["x-error-codes"].values())


def test_redaction(monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_AI_API_KEY", "opaque-key-123")
    for secret in [
        KEY,
        TOKEN,
        "Bearer abcdefghi",
        "X-Api-Key: aabbccdd",
        "postgresql://u:p@host/db",
        "https://u:p@host",
        "evidence-quarantine/path",
        "PASSWORD=1234",
        "13912345678",
    ]:
        assert SENSITIVE.search(secret)
        assert secret not in clean(secret)
    assert "opaque-key-123" not in clean("output opaque-key-123")
    assert ledger.amount((Decimal("0.1"), Decimal("0.2")), 1, 1) == Decimal(".000001")
    assert [p.timeout for p in (port.PlannerProfile, port.CoderProfile, port.ReviewerProfile)] == [
        60,
        120,
        90,
    ]


def test_stale_bindings():
    c = dict(
        diffs={"a": "manual"},
        manual={"a": "hash"},
        report={"tested_commits_map": {"a": "sha"}},
        objections=[],
    )
    doc = dict(
        verdict="PASS",
        reviewed_commits_map={"a": "sha"},
        covers_manual_changes=True,
        blocking_issues=[],
        advisory_notes=[],
        objection_resolutions=[],
    )
    assert port.validate(port.ReviewerProfile, c, doc) == doc
    for bad in [
        dict(reviewed_commits_map={"a": "old"}),
        dict(reviewed_commits_map={}),
        dict(covers_manual_changes=False),
        dict(blocking_issues=[dict(repo_key="a", title="issue", detail="fix")]),
        dict(session_id="shared"),
    ]:
        with pytest.raises(ValueError):
            port.validate(port.ReviewerProfile, c, dict(doc, **bad))
    with pytest.raises(ValueError):
        port.validate(
            port.PlannerProfile,
            dict(repos={}, criteria=[dict(id="A1")]),
            dict(plan_summary="plan", repo_changes=[], testcases=[]),
        )


def test_cli_timeout(tmp_path, monkeypatch):
    p = adapter(tmp_path, monkeypatch)
    p.write_text(p.read_text().splitlines()[0] + "\nimport time\ntime.sleep(2)")
    with pytest.raises(Failure) as exc:
        cli(b"{}", 0.25, lambda: True)
    assert exc.value.reason == "TIMEOUT"


def test_expired_claim(api, gateway, monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_AI_EXECUTOR", "openai_compat")
    path, r, factory = start(api)
    with factory() as db:
        cmd = db.scalar(select(m.OutboxRow.id).filter_by(run_id=r["run_id"]))
    job = outbox._dispatch(factory, cmd, None, prepare=False)
    with factory.begin() as db:
        db.get(m.Usage, job.key).created_at -= timedelta(minutes=5)
    outbox.drain(factory)
    outbox.drain(factory)
    assert not gateway.calls
    view = detail(api, path + "/execution")
    assert view["phase"] == ledger.RETRY and view["cost_estimated"]
    send(
        api,
        path + "/operations",
        dict(action="RETRY", expected_state_version=view["state_version"]),
    )
    outbox.drain(factory)
    receipt = outbox.dispatch(factory, cmd)
    assert receipt["business_code_writes"] == 0 and len(gateway.calls) == 1
    assert len(detail(api, path)["open_decisions"]) == 1


def test_sensitive_input(api, monkeypatch):
    path, r, factory = start(api)
    response = send(
        api,
        path + "/operations",
        dict(action="CANCEL", expected_state_version=r["state_version"], reason=TOKEN),
        status=422,
    )
    assert TOKEN not in str(response)
    monkeypatch.setenv("ORCHESTRAIL_AI_EXECUTOR", "openai_compat")
    monkeypatch.setenv("ORCHESTRAIL_AI_BASE_URL", "https://user:" + KEY + "@invalid")
    result = api.get("admin/infra-readiness", headers={"X-Actor-Id": "manager"}).json()
    assert result["components"]["ai_executor"]["status"] == "DEGRADED"
    assert KEY not in str(result)
