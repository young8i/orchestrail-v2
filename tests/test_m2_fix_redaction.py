"""Static and dynamic diagnostics gates for the six M-2 fixes."""

import hashlib
import importlib
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from types import SimpleNamespace as Stub

import pytest
from fastapi import HTTPException

from orchestrail_v2.ai.drivers import engineer
from orchestrail_v2.ai.drivers.live import Failure
from test_m2_redaction import ACCESS, FILES, exercise
from test_mn01_fullstack import private
from test_mn01_review import home as installation
from test_secret_redaction_guard import scan

home = installation
PRODUCTION = {
    key: FILES[key]
    for key in (
        "device direct197 m2 m2_engineer m2_runtime ai.drivers.engineer api.outbox "
        "infra.gitlab workspace.git workspace.staging"
    ).split()
}
PRODUCTION["model_http197"] = ACCESS / "model_http197.py"
FIXTURES = {
    name: Path(__file__).with_name(name + ".py")
    for name in (
        "m2_cli",
        "m2_process",
        "test_m2_runtime",
        "test_m2_fixes",
        "test_m2_fix_redaction",
    )
}


@pytest.mark.parametrize("name", [*PRODUCTION, *FIXTURES])
def test_review_diagnostic_ast(name):
    file = (PRODUCTION | FIXTURES)[name]
    assert not scan(file, file.read_text())


def attempt(name, module, home, monkeypatch, raw, mapping):
    root = home.ROOT
    if name == "model_http197":
        return module.approved_host("http://example.invalid:" + raw)
    if name == "m2":
        monkeypatch.setattr(module, "console", Path.cwd)
        monkeypatch.setattr(
            module,
            "getpass",
            Stub(getpass=lambda *_: mapping, GetPassWarning=UserWarning),
        )
        return module.main(["enable-direct"])
    if name == "m2_runtime":
        return module.renew_checkout(root, None, lambda *_: mapping)
    if name == "m2_engineer":
        private(root / "run" / module.FLAG, json.dumps({"mode": raw, "model": mapping}))
        module.Business(root)
    if name == "ai.drivers.engineer":

        def noisy(*args, **kwargs):
            raise subprocess.CalledProcessError(2, raw, mapping.encode(), raw.encode())

        monkeypatch.setattr(module, "_binding", noisy)
        monkeypatch.setattr(module, "_job_aware", True)
        driver = Stub(job_authorized=True, job=raw, valid=lambda: True, timeout=1)
        return module.request(driver, dict(model=module.MODEL))
    if name == "workspace.staging":

        def failure(*args):
            raise ValueError(mapping)

        scope = Stub(role="relay", matches=failure)
        bad = Stub(owner_user_id=raw, org_id=raw)
        return module.renew(Stub(info=dict(scope=scope)), bad, bad, bad, bad, "DEVELOP")
    if name == "workspace.git":
        run = "a" * 32
        path = root / "runs" / run / "repo"
        admin = root / "mirrors/project/repo.git/worktrees/repo"
        path.mkdir(mode=0o700, parents=True)
        admin.mkdir(mode=0o700, parents=True)
        private(path / ".git", "gitdir: " + str(admin))
        private(admin / "commondir", "../..")
        private(admin / "gitdir", str(path / ".git"))
        private(admin / "HEAD", raw)
        private(admin / "index", mapping)
        monkeypatch.setattr(module, "command", lambda *_: mapping)
        return module.clean_checkout(root, "project", run, "repo", raw)
    if name == "infra.gitlab":
        from orchestrail_v2.workspace import staging

        adapter = object.__new__(module.GenericGitLabAdapter)
        adapter.users = {raw: 1}
        monkeypatch.setattr(module, "for_project", lambda *_: adapter)
        monkeypatch.setattr(module.registry, "binding", lambda *_: "bound")

        def stop(*args):
            raise ValueError(mapping)

        monkeypatch.setattr(staging, "pending", stop)
        return module.stage_plan(
            Stub(info={}),
            Stub(owner_user_id=raw),
            Stub(),
            Stub(dispatch_mode="TEMPORAL", workspace_snapshot={"binding": "bound"}),
            Stub(delivery_mode="SIMULATION"),
        )
    if name == "direct197":
        path = (
            "/v2/tasks/" + ("1" * 32) + "/deliveries/" + raw + "/repos/repo/reconcile"
        )
        request = Stub(
            url=Stub(path=path), scope=dict(raw_path=path.encode()), method="POST"
        )
        return module.scoped_write(request, dict(project_id=mapping))
    if name == "m2_process":
        result = subprocess.run(
            [sys.executable, "-IB", str(FIXTURES[name]), "node"],
            cwd=root,
            env=dict(PATH=os.defpath, HOME=str(root), ORCHESTRAIL_GITLAB_USERS=mapping),
            capture_output=True,
            timeout=10,
        )
        assert result.returncode == 1 and not result.stdout
        assert all(line.isdigit() for line in result.stderr.splitlines())
        return result.stderr
    if name == "m2_cli":
        code = (
            "import sys;d=sys.stdin.buffer.read();sys.stdout.buffer.write(d);"
            "sys.stderr.buffer.write(d);sys.exit(1)"
        )
        return engineer._exchange(
            [sys.executable, "-IB", "-c", code],
            root,
            dict(PATH=os.defpath, HOME=str(root)),
            (raw + mapping).encode(),
            time.monotonic() + 5,
            lambda: True,
        )
    if name == "test_m2_runtime":
        return module.drive(
            Stub(
                stdin=Stub(write=lambda *_: False, flush=lambda: None),
                stdout=Stub(readline=lambda: b"ok\n"),
            ),
            raw,
        )
    if name == "test_m2_fixes":
        from m2_engineer import proposal

        return proposal(
            dict(files={}),
            dict(
                files=[
                    dict(
                        repo_key=raw,
                        path="absent.txt",
                        operation="CREATE",
                        content=mapping,
                    )
                ]
            ),
        )
    if name == "test_m2_fix_redaction":
        return attempt("m2_cli", None, home, monkeypatch, raw, mapping)
    return exercise(name, module, home, raw, mapping, monkeypatch)


@pytest.mark.parametrize("name", [*PRODUCTION, *FIXTURES])
def test_review_dynamic_sentinel(name, home, monkeypatch, capfd, caplog):
    raw = secrets.token_urlsafe(34)
    actor = secrets.token_urlsafe(21)
    mapping = json.dumps({actor: secrets.randbelow(90000000) + 10000000})
    module = importlib.import_module(("orchestrail_v2." if "." in name else "") + name)
    if name == "test_m2_runtime":
        monkeypatch.setattr(module.io, "select", lambda *a: ([True], [], []))
    with caplog.at_level(logging.DEBUG):
        try:
            result = attempt(name, module, home, monkeypatch, raw, mapping)
        except (
            HTTPException,
            ValueError,
            Failure,
            subprocess.CalledProcessError,
        ) as err:
            result = (
                type(err).__name__,
                repr(err),
                str(err),
                getattr(err, "detail", None),
            )
        out, stderr = capfd.readouterr()
    rendered = repr(
        (result, out, stderr, caplog.text, [r.args for r in caplog.records])
    )
    for sample in (raw, actor, mapping):
        fragments = [sample[i : i + 7] for i in range(len(sample) - 6)]
        fragments.append(hashlib.sha256(sample.encode()).hexdigest()[:7])
        if any(part in rendered for part in fragments):
            pytest.fail("private output detected", pytrace=False)
    if stderr or out != ("ok=false\n" if name == "m2" else ""):
        pytest.fail("unexpected diagnostic output", pytrace=False)
