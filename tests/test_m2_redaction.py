"""One changing sentinel at each M-2 production boundary. Never echo a failing value."""

import asyncio
import hashlib
import importlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from types import SimpleNamespace as Stub

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from orchestrail_v2.diagnostics import PrivateDict
from test_mn01_fullstack import ACCESS, private
from test_mn01_review import device, home as installation
from test_secret_redaction_guard import scan

home = installation
ROOT = ACCESS.parents[2]
FILES = {
    **{
        name: ACCESS / (name + ".py")
        for name in (
            "device direct197 injection m1_window native197 service m2 m2_registry "
            "m2_runtime m2_engineer"
        ).split()
    },
    "issuer": ACCESS.parent / "issuer.py",
    "edge": ACCESS / "edge.conf",
    **{
        name: ROOT / "src/orchestrail_v2" / (name.replace(".", "/") + ".py")
        for name in (
            "ai.drivers.engineer ai.drivers.live ai.drivers.offline ai.runtime "
            "api.ai_steps api.app api.auth api.control api.engine api.evidence api.outbox "
            "api.simulation infra.gitlab node.auth node.preview node.routes node.service "
            "node.registry node.temporal workspace.git workspace.maintenance "
            "workspace.planning workspace.staging"
        ).split()
    },
}


@pytest.mark.parametrize("name", FILES)
def test_static_production_sinks(name):
    file = FILES[name]
    source = file.read_text()
    assert not scan(file, source)
    if name == "edge":
        assert "access_log off;" in source and "error_log /dev/null crit;" in source
        assert "log_format " not in source
    else:
        assert not any(
            token in source for token in ("traceback.print", "logging.exception(")
        )


def device_responses(module, service, marker, mapping, challenge):
    device(service.PRIVATE, "device.pub")
    instance = module.Device(service.PRIVATE, "https://local.invalid")
    requests = [Stub(cookies={module.COOKIE: value}) for value in (marker, mapping)]
    page = instance.begin(challenge, requests[0])
    if page.status_code != 200 or (service.PRIVATE / "request").read_text() != challenge:
        pytest.fail("device challenge not issued", pytrace=False)

    # Only a pending request reads the presence cookie. Retry with each private
    # input so both reach the real binding comparison without becoming the code.
    denied = []
    for request in requests:
        response = instance.begin(challenge, request)
        if response.status_code != 409:
            pytest.fail("unexpected device retry", pytrace=False)
        denied.append((response.body, response.raw_headers))
    return page.body, page.raw_headers, denied


def check_device_output(home, body, rendered):
    challenge = (home.PRIVATE / "request").read_text()
    digest = hashlib.sha256(challenge.encode()).hexdigest()
    code = digest[:12].upper()
    slot = f"<p>核对码 <strong>{code}</strong> · 3 分钟内有效</p>".encode()
    if (
        not isinstance(body, bytes)
        or slot not in body
        or re.findall(rb"[0-9a-fA-F]{12}", body) != [code.encode()]
        or rendered.lower().count(digest[:7]) != 1
        or any(challenge[i : i + 7] in rendered for i in range(len(challenge) - 6))
    ):
        pytest.fail("unexpected device output", pytrace=False)


def exercise(name, module, service, marker, mapping, monkeypatch):
    from orchestrail_v2.ai import port

    value = "password=" + marker
    bad = Stub(id=marker, org_id=marker, node_id=marker)
    root = service.ROOT

    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(2, marker, marker.encode(), marker.encode())

    if name == "service":
        # Enter the real startup exception fence under -IB with a forbidden ambient value.
        result = subprocess.run(
            [sys.executable, "-IB", str(FILES[name]), "node"],
            capture_output=True,
            env=dict(PATH=os.defpath, HOME=str(root), ORCHESTRAIL_GITLAB_USERS=mapping),
            cwd=root,
            timeout=10,
        )
        assert result.returncode == 1
        return result.stdout + result.stderr
    if name == "m2":
        monkeypatch.setattr(module, "console", lambda: Path.cwd())
        monkeypatch.setattr(module, "operate", fail)
        assert module.main(["check"]) == 1
        return
    if name == "edge":
        # No web server or real upstream. The public block must be unconditional.
        source = FILES[name].read_text()
        assert re.search(
            r"location [^\n]*?/v2/internal/\s*\{\s*return (403|404);\s*\}", source
        )
        path = "/v2/internal/nodes/" + marker + "/heartbeat"
        assert path.startswith("/v2/internal/") and "$request_body" not in source
        return
    if name == "device":
        return device_responses(module, service, marker, mapping, secrets.token_urlsafe(32))
    if name == "issuer":
        return module.check(not mapping)
    if name == "injection":
        monkeypatch.setenv("ORCHESTRAIL_GITLAB_USERS", mapping)
        return module.clean_environment()
    if name == "m1_window":
        monkeypatch.setattr(
            module,
            "run_child",
            lambda *a, **k: Stub(
                returncode=1, stdout=marker.encode(), stderr=marker.encode()
            ),
        )
        state = module.launch("print", marker)
        return state.returncode
    if name == "native197":
        return module.role_file(root, marker, business=True)
    if name == "direct197":
        path = "/v2/tasks"
        request = Stub(
            url=Stub(path=path), method="POST", scope={"raw_path": path.encode()}
        )
        return module.scoped_write(request, {"delivery_mode": "REAL", "users": mapping})
    if name == "m2_registry":
        device(service.PRIVATE, "device.pub")
        return module.principals(service.PRIVATE, {"subject": marker, "users": mapping})
    if name == "m2_runtime":
        with TestClient(module.control_app(None, "only-worker")) as client:
            response = client.post(
                "/v2/internal/nodes/heartbeat",
                headers={"X-Node-Id": "only-worker", "Origin": marker},
                json={"users": mapping},
            )
            assert response.status_code == 403
            return response.content
    if name == "m2_engineer":
        driver = module.Business(root)
        monkeypatch.setattr(driver, "_check", fail)
        return driver.permitted(None, bad, bad, bad, bad, None)
    if name == "ai.drivers.engineer":
        return module.invocation(dict(model=marker), port.CODER)
    if name == "ai.drivers.live":
        runner = module.CliAgentExecutor(
            port.CoderProfile, "engineer/text-model", 1, lambda: True, "key", False
        )
        monkeypatch.setattr(runner, "request", lambda *_: mapping.encode())
        with pytest.raises(module.Failure) as err:
            runner.execute_coding(dict(workspace_kind="REAL_GIT", files={}))
        return err.value
    if name == "ai.drivers.offline":
        return module.DeterministicExecutor().execute_coding(
            dict(workspace_kind="REAL_GIT", files={marker: {}})
        )
    if name == "ai.runtime":
        monkeypatch.setattr(module.l, "rows", lambda *_: [])
        monkeypatch.setattr(module.l, "pause", lambda *args: None)
        monkeypatch.setattr(
            module, "config", lambda *_: ("cli_agent", module.ENGINEER_MODEL)
        )
        return module.claim(
            Stub(info={"scope": True}),
            Stub(stage_label="RUNNING"),
            bad,
            bad,
            None,
            port.PlannerProfile,
            dict(goal=value),
        )
    if name == "api.ai_steps":
        monkeypatch.setattr(module.lab, "tree", lambda *_: root)
        monkeypatch.setattr(module.lab, "git", lambda *_: "index 0000000..abcdef1\n")
        return module.review_diffs(
            bad, dict(real_git=True, commits={"repo": marker}, heads={"repo": marker})
        )
    if name == "api.app":
        monkeypatch.setenv("ORCHESTRAIL_OIDC_ISSUER", marker)
        return module.create_app("invalid://" + marker, env="production")
    if name == "api.auth":
        return module.authenticate(Stub(scalar=lambda *_: None), marker)
    if name == "api.control":
        return module.owner_access(None, dict(org_id=marker), Stub(org_id="other"))
    if name == "api.engine":
        return module.rights(
            Stub(admission=dict(write={marker: ["repo"]})),
            Stub(owner_user_id="other"),
            "write",
        )
    if name == "api.evidence":
        monkeypatch.setattr(module, "read", lambda *_: value.encode())
        return module.restricted_text(Stub(kind="COMMAND_LOG"))
    if name == "api.outbox":
        monkeypatch.setattr(
            module,
            "_dispatch",
            lambda *a, **kw: module._PREPARED
            if kw["prepare"]
            else dict(
                code="TEMPORAL_DISPATCH_FAILED",
                command_key="safe",
                task_queue="dedicated",
                outbox_status="DISPATCHING",
                users=mapping,
                retryable=True,
                message="unavailable",
            ),
        )
        return module.dispatch(None, marker, object())
    if name == "api.simulation":
        return module.reviewed(dict(reports=[dict(log=marker)], reviews=[]))
    if name == "infra.gitlab":
        monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
        path = root / "private/infra/projects"
        path.mkdir(mode=0o700)
        private(path / "invalid", mapping)
        monkeypatch.setenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR", str(path))
        return module.configured(False)
    if name == "node.auth":
        return module.trust(value)
    if name == "node.preview":
        return module.safe(value.encode())
    if name == "node.routes":
        return module.register(None, Stub(node_id="other"), (marker, {}))
    if name == "node.registry":
        monkeypatch.setenv("ORCHESTRAIL_DISPATCH_MODE", marker)
        return module.mode()
    if name == "node.service":
        monkeypatch.setattr(module.auth, "call", lambda *a, **k: {"node_id": marker})
        return module.Monitor.post(Stub(control=marker), "register")
    if name == "node.temporal":
        receiver = module.TemporalOutboxReceiver(Stub(namespace="step2"), None)
        return asyncio.run(receiver.deliver(marker, {"namespace": marker}, "PLAN"))
    if name == "workspace.git":
        monkeypatch.setattr(
            module,
            "run_child",
            lambda *a, **kw: Stub(
                returncode=1, stdout=marker.encode(), stderr=marker.encode()
            ),
        )
        return module.command(root, root, "fetch", value)
    if name == "workspace.planning":
        monkeypatch.setattr(module.lab, "matches", lambda *_: False)
        return module.code_context(bad, dict(commits={"repo": marker}))
    if name == "workspace.maintenance":
        (root / "lab/runs").mkdir(mode=0o700)
        monkeypatch.setattr(module.lab, "root", lambda: root / "lab")
        bad.temporal_namespace = marker
        db = Stub(
            info={"scope": Stub(namespace="new")}, execute=lambda *_: [(bad, bad)]
        )
        return module.collect(db, marker)
    if name == "workspace.staging":
        bad.workspace_snapshot = dict(heads={marker: value})
        monkeypatch.setattr(module.registry, "registry", fail)
        return module.verify(bad, bad, bad)
    pytest.fail("uncovered M-2 module")


@pytest.mark.parametrize("name", FILES)
def test_dynamic_private_boundary(name, home, monkeypatch, capfd, caplog):
    monkeypatch.syspath_prepend(str(ACCESS.parent))
    token = secrets.token_urlsafe(36)
    principal = secrets.token_urlsafe(24)
    mapping = json.dumps({principal: secrets.randbelow(90000000) + 10000000})
    module = None
    if name != "edge":
        module = importlib.import_module(
            ("orchestrail_v2." if "." in name else "") + name
        )
    payload = PrivateDict(users=mapping, observer=token)
    with caplog.at_level(logging.DEBUG):
        try:
            result = exercise(name, module, home, token, mapping, monkeypatch)
        except (HTTPException, ValueError, subprocess.CalledProcessError) as err:
            result = (
                type(err).__name__,
                str(err),
                repr(err),
                getattr(err, "detail", None),
            )
    out, err = capfd.readouterr()
    if name == "m2":
        assert out == "ok=false\n"
    else:
        assert not out
    assert not err
    if name == "service":
        assert result == b"service failed\n"
    combined = repr(
        (payload, result, out, err, caplog.text, [r.args for r in caplog.records])
    )
    fragments = [
        raw[i : i + 7]
        for raw in (token, principal, mapping)
        for i in range(len(raw) - 6)
    ]
    if any(fragment in combined for fragment in fragments):
        pytest.fail("private data reached a diagnostic boundary", pytrace=False)
    if name == "device":
        check_device_output(home, result[0], combined)
