"""No owner login, real credential, real provider or network in these tests."""

import importlib
import json
from pathlib import Path
import subprocess
import time

import pytest

from orchestrail_v2.ai import port
from orchestrail_v2.ai.drivers import engineer, live


@pytest.fixture
def native(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "deploy/mn01/access"))
    return importlib.import_module("native197")


def test_launcher_rejects_remote_or_unattended_login(monkeypatch, native):
    launcher = native.launcher
    monkeypatch.setattr(launcher, "local", lambda: False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail())
    with pytest.raises(ValueError):
        launcher.login()


def test_native_alias_requires_strict_tls_and_limits(native):
    cfg = {"provider": {"engineer": {"options": {}, "models": {"text-model": {}}}}}
    options = cfg["provider"]["engineer"]["options"]
    model = dict(
        id="text-model",
        providerID="engineer",
        api={"id": "text-model", "npm": "@ai-sdk/openai-compatible"},
        status="active",
        limit={"output": 4096},
    )

    def check(url):
        options["baseURL"] = url
        native.route(cfg, engineer.MODEL + "\n" + json.dumps(model))

    official = "https://" + native.launcher.OFFICIAL
    check(official + "/v1")
    for url in [
        "http://127.0.0.1",
        "http://" + native.launcher.OFFICIAL,
        official + ".example.invalid",
        official + ":443#fragment",
        official + ":8443",
        "https://userinfo@" + native.launcher.OFFICIAL,
    ]:
        with pytest.raises(ValueError):
            check(url)
    model["limit"]["output"] = 65536
    check(official)
    model["api"]["npm"] = "other"
    with pytest.raises(ValueError):
        check(official)
    model["api"]["npm"] = "@ai-sdk/openai-compatible"
    model["api"]["url"] = "http://example.invalid"
    with pytest.raises(ValueError):
        check(official)


def test_native_policy_all_roles_and_overrides(native, tmp_path):
    cfg = native.launcher.POLICY.copy()
    agent = dict(
        model=dict(providerID="engineer", modelID="text-model"),
        steps=1,
        options={"max_tokens": 4096},
        tools={},
        permission=[
            dict(action="deny", permission=p, pattern=q)
            for p, q in [
                ("*", "*"),
                ("external_directory", "*"),
                ("external_directory", f"{tmp_path}/data/engineer/tool-output/*"),
            ]
        ],
    )
    native.effective(tmp_path, cfg, agent)
    for role in engineer.ROLES.values():
        assert "steps: 1" in native.role_file(tmp_path, role)
    for key, value in [
        ("plugin", ["bad"]),
        ("tools", {"*": True}),
        ("mcp", {"bad": True}),
    ]:
        with pytest.raises(ValueError):
            native.effective(tmp_path, {**cfg, key: value}, agent)
    for key, value in [
        ("steps", 2),
        ("options", {"max_tokens": 32000}),
        ("tools", {"bash": True}),
        ("permission", agent["permission"] + [{"action": "allow"}]),
    ]:
        with pytest.raises(ValueError):
            native.effective(tmp_path, cfg, {**agent, key: value})


def test_reviewer_new_home_and_private_read_only_reference(
    native, tmp_path, monkeypatch
):
    root = tmp_path.resolve()
    launcher = native.launcher
    identity = root / "dedicated"
    for folder in (identity, identity / "data", identity / "data/engineer"):
        folder.mkdir(mode=0o700)
    auth = identity / "data/engineer/auth.json"
    auth.touch(mode=0o600)
    monkeypatch.setattr(launcher, "APP", root)
    monkeypatch.setattr(launcher, "INSTANCE", identity)
    monkeypatch.setattr(launcher, "check_install", lambda: None)
    monkeypatch.setattr(native, "effective", lambda *args: None)
    monkeypatch.setattr(native, "route", lambda *args: None)
    homes = []

    def inspect(command, cwd, env, data, deadline, valid):
        assert "(deny network*)" in command[8]
        assert "run" not in command and not data
        assert env["ENGINEER_DISABLE_MEMORY"] == "1"
        return b'{"loggedIn":true}'

    monkeypatch.setattr(engineer, "_exchange", inspect)
    for role in engineer.ROLES.values():
        with native.fresh(role, 1, lambda: True) as (cmd, cwd, env, host):
            assert "(deny network-bind network-inbound)" in cmd[-2]
            assert f'(deny file-write* (subpath "{identity}"))' in cmd[-2]
            assert (Path(env["XDG_DATA_HOME"]) / "engineer/auth.json").resolve() == auth
            assert Path(env["HOME"]) != identity / "home"
            assert (cwd / ".engineer/agents" / (role + ".md")).is_file()
            homes.append(Path(env["HOME"]))
    assert len(set(homes)) == 3 and not any(p.exists() for p in homes)
    assert auth.exists()
    auth.chmod(0o644)
    with pytest.raises(ValueError):
        with native.fresh("ot-plan", 1, lambda: True):
            pytest.fail()


def test_roles_reject_extra_directory_and_untrusted_inputs(native):
    repos = {"order-api": {}, "shop-web": {}}
    for profile, key in [
        (port.PLANNER, "repos"),
        (port.CODER, "files"),
        (port.REVIEW, "diffs"),
    ]:

        def invoke(context):
            return engineer.invocation(
                dict(
                    model=engineer.MODEL,
                    messages=[{}, dict(content=json.dumps(context))],
                    max_tokens=4096,
                    response_format={"json_schema": {"strict": True}},
                ),
                profile,
            )

        ctx = {key: repos, "report": {}}
        argv, data = invoke(ctx)
        assert native.check(argv, data) == engineer.ROLES[profile]
        with pytest.raises(ValueError):
            native.check((*argv, "--dir", "/"), data)
        with pytest.raises(ValueError):
            native.check(*invoke({key: {**repos, "other": {}}, "report": {}}))
        with pytest.raises(ValueError):
            native.check(*invoke(dict(ctx, extra="Bearer fixture-only")))
        if profile == port.REVIEW:
            with pytest.raises(ValueError):
                native.check(*invoke(dict(ctx, files=repos)))


def test_deadline_and_fence_precede_launch(monkeypatch, tmp_path):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail())
    for deadline, code in [(0, port.UNAVAILABLE), (time.monotonic() + 10, port.FENCE)]:
        with pytest.raises(live.Failure) as failure:
            engineer._exchange([], tmp_path, {}, b"", deadline, lambda: False)
        assert failure.value.code == code


def test_native_counters_are_never_silently_discarded():
    def event(kind, **values):
        return json.dumps(
            dict(
                type=kind,
                sessionID="demo",
                part=dict(
                    type=kind.replace("_", "-"),
                    sessionID="demo",
                    messageID="m",
                    **values,
                ),
            )
        )

    def wire(value):
        return "\n".join(
            [
                event("step_start"),
                event("text", text=value),
                event(
                    "step_finish",
                    reason="stop",
                    tokens=dict(
                        input=31, output=5, reasoning=2, cache=dict(read=3, write=1)
                    ),
                ),
            ]
        ).encode()

    driver = live.CliAgentExecutor(
        port.PlannerProfile, engineer.MODEL, 1, lambda: True, "", False
    )
    with pytest.raises(ValueError):
        engineer.decode(wire("bad"), detailed=True, driver=driver)
    assert driver.usage["total_tokens"] == 42
    assert driver.usage["prompt_tokens_details"]["cached_tokens"] == 3
