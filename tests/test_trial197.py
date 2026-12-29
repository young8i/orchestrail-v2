"""Non-secret tests of the opt-in scope. No corporate destinations are contacted."""

from types import SimpleNamespace as Record
from pathlib import Path
import hashlib
import importlib
import json

import pytest


@pytest.fixture
def native(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "deploy/mn01/access"))
    n = importlib.import_module("native197")
    h = n.trial
    monkeypatch.setattr(h, "FLAG_PATH", tmp_path.resolve() / "enabled")
    monkeypatch.setattr(h, "AUTHORITY", hashlib.sha256(b"192.0.2.1:80").hexdigest())
    monkeypatch.setattr(h, "verify_nginx", lambda: True)
    return n


def test_private_opt_in_is_revocable_and_bound_to_explicit_authority(native):
    h = native.trial
    good = "http://192.0.2.1:80/stub/v1"
    with pytest.raises(ValueError):
        h.fixed_host(good)
    h.FLAG_PATH.write_bytes(h.FLAG)
    h.FLAG_PATH.chmod(0o600)
    assert h.fixed_host(good) == "192.0.2.1"
    for url in [
        "http://192.0.2.1/stub/v1",
        "http://192.0.2.1:81/stub/v1",
        "http://192.0.2.2:80/stub/v1",
        "http://192.0.2.1:80@other.invalid/stub/v1",
        "http://other@192.0.2.1:80/stub/v1",
        "http://192.0.2.1:080/stub/v1",
        good + "?redirect=1",
        good + "#x",
        "http://192.0.2.1:80/wrong",
    ]:
        with pytest.raises(ValueError):
            h.fixed_host(url)
    h.FLAG_PATH.chmod(0o644)
    assert not h.enabled()
    h.FLAG_PATH.unlink()
    assert not h.enabled()


def test_route_cannot_change_via_catalog_or_model_options(native):
    h = native.trial
    h.FLAG_PATH.write_bytes(h.FLAG)
    h.FLAG_PATH.chmod(0o600)
    options = {}
    provider = {
        "options": {"baseURL": "http://192.0.2.1:80/test/v1"},
        "models": {"text-model": {"options": options}},
    }
    cfg = {"provider": {"engineer": provider}}
    model = dict(
        id="text-model",
        api={"id": "text-model", "npm": "@ai-sdk/openai-compatible"},
        providerID="engineer",
        status="active",
    )

    def check():
        return native.route(cfg, "engineer/text-model\n" + json.dumps(model))

    assert check() == "192.0.2.1"
    for obj in [options, model["api"]]:
        obj["url"] = "http://192.0.2.2:80/test/v1"
        with pytest.raises(ValueError):
            check()
        del obj["url"]


def test_untrusted_or_live_tasks_rejected(native, monkeypatch):
    from orchestrail_v2.api import lab

    for name in (
        "ORCHESTRAIL_TEMPORAL",
        "ORCHESTRAIL_GITLAB_BASE_URL",
        "ORCHESTRAIL_LOCAL_PILOT",
    ):
        monkeypatch.delenv(name, raising=False)
    db = Record(info={"pilot": None})
    repos = [
        dict(
            repo_key=k,
            baseline=f"sandbox-{k}-1",
            target_branch="main",
            node="mn01-196",
            status="READY",
        )
        for k in native.REPOS
    ]
    job = Record(
        org="demo-196",
        project="mall-core",
        model=native.engine.MODEL,
        driver="cli_agent",
        phase="PLANNING",
        context={
            "goal": native.GOAL,
            "criteria": native.CRITERIA,
            "repos": {
                k: (lab.TEMPLATE / k / f).read_text() for k, f in native.REPOS.items()
            }
        },
    )
    project = Record(
        id=job.project,
        org_id=job.org,
        policy_version="policy-196",
        repos_json=json.dumps(repos),
    )
    task = Record(
        owner_user_id="developer196",
        project_id=job.project,
        org_id=job.org,
        external_source="",
    )
    revision = Record(
        delivery_mode="SIMULATION",
        goal=native.GOAL,
        acceptance_criteria_json=json.dumps(native.CRITERIA),
        source_refs_json={},
    )

    def eligible():
        return native.permitted(db, job, task, project, revision, None)

    assert eligible()
    for obj, k, bad in [
        (db, "info", {"pilot": object()}),
        (project, "id", "business"),
        (project, "repos_json", json.dumps(repos[:1])),
        (
            project,
            "repos_json",
            json.dumps([repos[0], dict(repos[1], baseline="live")]),
        ),
        (task, "owner_user_id", "other"),
        (job, "org", "other"),
        (task, "external_source", "external"),
        (revision, "delivery_mode", "REAL"),
        (revision, "goal", "other"),
        (revision, "source_refs_json", {"extra_sources": ["x"]}),
        (job, "context", {"repos": {"shop-web": "anything"}}),
    ]:
        original = getattr(obj, k)
        setattr(obj, k, bad)
        assert not eligible()
        setattr(obj, k, original)
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_BASE_URL", "https://example.invalid")
    assert not eligible()


def test_sandbox_replaces_login_tunnel_without_expanding_access(native, tmp_path):
    with native.launcher.isolated(tmp_path.resolve()) as (cmd, opts):
        env = opts["env"]
        native.trial.restrict(cmd, env, 18333)
        assert "HTTPS_PROXY" not in env
        assert env["HTTP_PROXY"] == "http://127.0.0.1:18333"
        assert cmd[-2].count("allow network-outbound") == 1
        assert cmd[-2].endswith(
            '(deny network*)(allow network-outbound (remote ip "localhost:18333"))'
        )
