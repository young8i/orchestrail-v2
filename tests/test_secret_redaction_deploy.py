"""Service wrappers and deployment health, using only isolated fake dependencies."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from test_secret_redaction import ACCESS, FAKES, KEYS, PERSON, UID, failure
import test_secret_redaction as base

from orchestrail_v2.infra import gitlab, preflight, storage

isolated = base.isolated


@pytest.mark.parametrize("entry", ["check197", "service", "json", "text"])
def test_probe_surfaces(isolated, monkeypatch, entry):
    import check197
    import service

    calls = []

    def verify(client, key, user):
        calls.append(
            user == PERSON
            and client.users[user] == UID
            and client.secret(key)[1] == FAKES[KEYS[0]]
            and client.observer(key) == FAKES[KEYS[1]]
        )
        raise RuntimeError(repr(vars(client)) + FAKES[KEYS[0]])

    def upstream():
        raise ValueError(repr(FAKES))

    monkeypatch.setattr(gitlab.LiveGitLab, "verify", verify)
    for name in ("oidc", "minio", "ai_executor", "postgres", "docker"):
        mode, keys, _ = preflight.PROBES[name]
        monkeypatch.setitem(preflight.PROBES, name, (mode, keys, upstream))
    monkeypatch.setattr(
        sys, "argv", ["preflight"] + ([] if entry == "text" else ["--json"])
    )
    if entry == "check197":
        monkeypatch.setattr(check197, "configure", lambda: None)
        assert check197.main() == 1
    elif entry == "service":
        monkeypatch.setattr(service, "configure", lambda role: None)
        with pytest.raises(SystemExit) as caught:
            service.main("preflight")
        assert caught.value.code == 1
    else:
        assert preflight.main() == 1
    output = isolated().out
    assert calls == [True]
    if entry == "text":
        assert len(output.splitlines()) == 7 and "gitlab UNREACHABLE" in output
    else:
        data = json.loads(output)
        assert data.keys() == preflight.PROBES.keys()
        assert data["gitlab"]["status"] == "UNREACHABLE"
        assert data["temporal"]["status"] == "NOT_CONFIGURED"
        assert sum(row["status"] == "DEGRADED" for row in data.values()) == 5


def test_service_status_rejects_extra_child_output(isolated, tmp_path):
    # Exercise the actual shell function in isolation. No launchctl or live scripts.
    body = (
        (ACCESS / "manage").read_text().split("verify196() {", 1)[1].split("\n}", 1)[0]
    )
    script = 'running() { return 0; }\nservice() { printf "%s\\n" "$PAYLOAD"; }\nverify196() {'
    script += body + "\n}\nverify196"
    status = "review_socket True\nworker_recent True\nhealth 200"
    for payload, expected in (
        (status, status),
        (status.replace("200", "503"), status.replace("200", "503")),
        (status.replace("True", "False"), status.replace("True", "False")),
        (status + "\n" + FAKES["COOKIE"], None),
    ):
        result = subprocess.run(
            ["/bin/sh", "-c", script],
            cwd=tmp_path,
            text=True,
            capture_output=True,
            env={"PATH": "/usr/bin:/bin", "PAYLOAD": payload},
        )
        isolated(result.stdout, result.stderr)
        assert result.returncode == int(payload != status)
        if expected is not None:
            assert expected in result.stdout
        else:
            assert "health 200" not in result.stdout


def test_service_health_uses_only_status(isolated, monkeypatch):
    from contextlib import nullcontext

    import service
    import sqlalchemy.orm

    monkeypatch.setattr(sqlalchemy, "create_engine", lambda url: object())
    monkeypatch.setattr(
        sqlalchemy.orm,
        "Session",
        lambda engine: nullcontext(SimpleNamespace(get=lambda *args: None)),
    )
    monkeypatch.setattr(
        storage, "socket_path", lambda: SimpleNamespace(is_socket=lambda: True)
    )
    response = SimpleNamespace(status_code=200, text=repr(FAKES))
    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kwargs: object())
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: nullcontext(
            SimpleNamespace(get=lambda *args, **kwargs: response)
        ),
    )
    service.health()
    assert isolated().out.splitlines() == [
        "review_socket True",
        "worker_recent False",
        "health 200",
    ]


def test_setup_stops_without_initialization_exception(isolated, monkeypatch, tmp_path):
    import pwd
    import runpy

    import injection

    def stop(root):
        raise ValueError(FAKES["PASSWORD"])

    root = tmp_path / "Orchestrail196"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    monkeypatch.setattr(
        pwd, "getpwuid", lambda _: SimpleNamespace(pw_dir=str(root.parent.resolve()))
    )
    monkeypatch.setattr(injection, "initialize", stop)
    monkeypatch.setattr(sys, "argv", ["setup.py", "init"])
    previous = os.umask(0o077)
    try:
        with pytest.raises(SystemExit) as caught:
            runpy.run_path(str(ACCESS / "setup.py"), run_name="__main__")
    finally:
        os.umask(previous)
    assert caught.value.code
    isolated(failure(caught.value))


def test_private_injection_and_isolation(isolated, monkeypatch):
    import injection

    from orchestrail_v2.node import auth

    keys = KEYS[2:4]
    monkeypatch.setattr(injection, "names", lambda path: set(keys))
    monkeypatch.setattr(injection, "read", lambda path: FAKES[path.name])
    values = injection.group(Path("synthetic"), keys)
    assert all(values[key] == FAKES[key] for key in keys)
    monkeypatch.setattr(storage, "_worker_keys", None)
    storage.isolate_worker()
    assert storage.identity() == "CLEAN_"
    assert not any(key in os.environ for key in keys)
    assert all(storage._worker_keys[key] == FAKES[key] for key in keys)
    monkeypatch.setenv("ORCHESTRAIL_NODE_TRUST_FILE", "synthetic")
    monkeypatch.setattr(
        auth,
        "private_json",
        lambda _: {"demo-node": {"key": FAKES["PASSWORD"], "org_id": "demo"}},
    )
    spec = auth.trust("demo-node")
    assert spec["key"] == FAKES["PASSWORD"]
    isolated(repr(values), repr(storage._worker_keys), repr(spec))


def test_paired_delivery_and_observation(isolated, monkeypatch):
    monkeypatch.delenv(KEYS[1])
    projects = {}
    pairs = {}
    for i, key in enumerate(("order-api", "shop-web"), 1):
        projects[key] = dict(id=i, bot=i + 2, token_id=i + 4, path="demo/" + key)
        suffix = key.upper().replace("-", "_")
        pairs[key] = FAKES[KEYS[0]] + str(i), FAKES[KEYS[1]] + str(i)
        monkeypatch.setenv("ORCHESTRAIL_GITLAB_TOKEN_" + suffix, pairs[key][0])
        monkeypatch.setenv("ORCHESTRAIL_GITLAB_OBSERVER_" + suffix, pairs[key][1])
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_PROJECTS", json.dumps(projects))
    seen = []

    def verify(client, key, user):
        seen.append(
            user == PERSON
            and pairs[key] == (client.secret(key)[1], client.observer(key))
        )
        return seen[-1]

    monkeypatch.setattr(gitlab.LiveGitLab, "verify", verify)
    ready = preflight.check("gitlab")
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_OBSERVER_SHOP_WEB", pairs["order-api"][1])
    refused = preflight.check("gitlab")
    isolated(ready.model_dump_json(), refused.model_dump_json())
    assert seen == [True, True]
    assert (ready.status, refused.status) == ("READY", "DEGRADED")


def test_node_invalid_role(isolated, monkeypatch):
    from orchestrail_v2.node import __main__ as node

    monkeypatch.setattr(sys, "argv", ["node", FAKES["COOKIE"]])
    with pytest.raises(SystemExit) as caught:
        node.main()
    assert caught.value.code == 2 and "usage" in isolated().err


@pytest.mark.parametrize("method", ["POST", "PUT", "AI"])
def test_write_transport_debug_logs(isolated, method, monkeypatch, caplog):
    from orchestrail_v2.ai.drivers import live
    from orchestrail_v2.domain.models import DeliveryMode
    import logging

    transport_log = logging.getLogger("httpcore.http11")
    caplog.set_level(logging.DEBUG, logger=transport_log.name)
    calls = []

    def reply(request):
        if method == "AI":
            calls.append(request.headers["Authorization"].endswith(FAKES[KEYS[8]]))
        else:
            calls.append(
                request.headers["PRIVATE-TOKEN"] == FAKES[KEYS[0]]
                and request.method == method
            )
        transport_log.debug("response headers %s", {"set-cookie": FAKES["COOKIE"]})
        return httpx.Response(503)

    transport = httpx.MockTransport(reply)
    if method == "AI":
        gateway = live.gateway()
        monkeypatch.setattr(live, "gateway", lambda: dict(gateway, transport=transport))
        executor = live.OpenAICompatExecutor(
            None, "fixture", 1, lambda: True, "op", False
        )
        with pytest.raises(live.Failure) as caught:
            executor.request({"model": "fixture"})
        assert caught.value.reason == "UPSTREAM_5XX"
    else:
        client = gitlab.LiveGitLab()
        client.http.close()
        req = SimpleNamespace(
            mode=DeliveryMode.REAL,
            gitlab_project_path="demo/order-api",
            repo_key="order-api",
            tested_commit_sha="a" * 40,
            mr_title="title",
            mr_description="description",
            source_branch="fixture",
            target_branch="main",
        )
        pending = [{"iid": 1, "sha": req.tested_commit_sha}] if method == "PUT" else []
        monkeypatch.setattr(client.service, "_list_open_mrs", lambda _: pending)
        with httpx.Client(transport=transport, trust_env=False) as http:
            client.service._http = http
            with pytest.raises(httpx.HTTPError) as caught:
                client.service.upsert_mr(req, previous="!1" if pending else None)
    isolated(str(caught.value), repr(caught.value))
    assert calls == [True]
