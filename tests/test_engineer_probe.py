"""Exercise the offline capability probe without a login or model request."""

from pathlib import Path
import runpy

import httpx
import pytest


probe = runpy.run_path(str(Path(__file__).parents[1] / "deploy/engineer_probe.py"))


def test_probe_rejects_merged_policy_and_reused_state(tmp_path):
    deny = [
        dict(permission="*", pattern="*", action="deny"),
        dict(permission="external_directory", pattern="*", action="deny"),
        dict(
            permission="external_directory",
            pattern=f"{tmp_path}/data/engineer/tool-output/*",
            action="deny",
        ),
    ]
    agent = dict(
        name="ot-review",
        permission=deny,
        model=dict(providerID="engineer_local_h200", modelID="DeepSeek-Flash"),
    )
    session = dict(id="ses_123", directory=str(tmp_path), permission=deny)
    routes = {
        "/config": probe["POLICY"].copy(),
        "/provider": {"connected": []},
        "/session/ses_123": session.copy(),
        "/agent": [agent],
        "/session": [],
        "/session/ses_123/message": [],
        "/mcp": {},
        "/plugin/installed": {"plugins": []},
        "/experimental/tool": [{"id": "bash"}],
    }

    def respond(request):
        if request.method == "POST":
            assert request.url.path == "/session"
            return httpx.Response(200, json=session)
        return httpx.Response(200, json=routes[request.url.path])

    with httpx.Client(
        base_url="http://127.0.0.1", transport=httpx.MockTransport(respond)
    ) as client:
        result = probe["inspect"](client, tmp_path)
        assert result["model_tools"] == 1 and result["global_tools_disabled"]
        assert not result["provider_connected"]
        for obj, key, value in (
            (agent, "permission", deny + [dict(deny[-1], action="allow")]),
            (routes["/config"], "hooks", {"enabled": True}),
            (routes["/config"], "memory", {"enabled": True}),
            (routes["/config"], "tools", {"*": False, "read": True}),
            (routes["/session/ses_123"], "permission", []),
            (routes, "/session", [session]),
            (routes, "/mcp", {"shell": {}}),
            (routes, "/plugin/installed", {"plugins": ["custom"]}),
            (routes, "/session/ses_123/message", [{"role": "user"}]),
            (session, "permission", []),
        ):
            previous = obj[key]
            obj[key] = value
            with pytest.raises(ValueError, match="unverified engineer policy"):
                probe["inspect"](client, tmp_path)
            obj[key] = previous


def test_probe_cleans_up_on_failure(monkeypatch):
    roots = []

    def fail(*args, cwd, env, **kwargs):
        roots.append(cwd)
        assert env["HOME"] == str(cwd) and cwd.stat().st_mode & 0o077 == 0
        assert "ORCHESTRAIL_AI_API_KEY" not in env
        return b"unexpected version"

    monkeypatch.setenv("ORCHESTRAIL_AI_API_KEY", "synthetic")
    monkeypatch.setattr(probe["subprocess"], "check_output", fail)
    for _ in range(2):
        with pytest.raises(ValueError, match="unverified engineer policy"):
            probe["probe"]()
    assert len(set(roots)) == 2 and not any(root.exists() for root in roots)
