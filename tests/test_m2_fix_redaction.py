"""Static and dynamic diagnostics gates for the six M-2 fixes."""

import base64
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
from test_m2_redaction import ACCESS, FILES, check_device_output, device_responses, exercise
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


def private_samples():
    raw = secrets.token_urlsafe(34)
    actor = secrets.token_urlsafe(21)
    mapping = json.dumps({actor: secrets.randbelow(90000000) + 10000000})
    return raw, actor, mapping


def check_private_output(rendered, raw, actor, mapping):
    for sample in (raw, actor, mapping):
        fragments = [sample[i : i + 7] for i in range(len(sample) - 6)]
        prefix = hashlib.sha256(sample.encode()).hexdigest()[:7]
        if prefix in rendered.lower() or any(part in rendered for part in fragments):
            pytest.fail("private output detected", pytrace=False)


@pytest.mark.parametrize("name", [*PRODUCTION, *FIXTURES])
def test_review_dynamic_sentinel(name, home, monkeypatch, capfd, caplog):
    raw, actor, mapping = private_samples()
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
    check_private_output(rendered, raw, actor, mapping)
    if name == "device":
        check_device_output(home, result[0], rendered)
    if stderr or out != ("ok=false\n" if name == "m2" else ""):
        pytest.fail("unexpected diagnostic output", pytrace=False)


@pytest.mark.parametrize("kind", ["digits", "numeric-prefix", "mixed"])
def test_device_challenge_boundary(home, kind, capfd, caplog):
    import device

    # Explicit synthetic issuer inputs. Never select or retry a random challenge.
    byte = {"digits": 154, "numeric-prefix": 46, "mixed": 1}[kind]
    challenge = base64.urlsafe_b64encode(bytes([byte]) * 32).rstrip(b"=").decode()
    code = hashlib.sha256(challenge.encode()).hexdigest()[:12].upper().encode()
    if code.isdigit() != (kind == "digits") or code[:7].isdigit() != (kind != "mixed"):
        pytest.fail("invalid synthetic challenge class", pytrace=False)

    raw, actor, mapping = private_samples()
    with caplog.at_level(logging.DEBUG):
        body, headers, denied = device_responses(device, home, raw, mapping, challenge)
        out, err = capfd.readouterr()
    diagnostics = (out, err, caplog.text, [r.args for r in caplog.records])
    if out or err:
        pytest.fail("unexpected diagnostic output", pytrace=False)

    def check(page, extra=None):
        rendered = repr((page, headers, denied, diagnostics, extra))
        check_private_output(rendered, raw, actor, mapping)
        check_device_output(home, page, rendered)

    check(body)
    # The same bytes must still trip the guard if derived from a protected input.
    with pytest.raises(pytest.fail.Exception, match="private output detected"):
        check_private_output(repr(body), challenge, actor, mapping)

    wrong = code[:-1] + (b"0" if code[-1:] != b"0" else b"1")
    invalid = [
        body.replace(b"strong", b"em"),
        body.replace(code, wrong),
        body + code,
        body + wrong,
        body + challenge.encode(),
    ]
    if not code.isdigit():
        invalid.append(body.replace(code, code.lower()))
    for page in invalid:
        with pytest.raises(pytest.fail.Exception, match="unexpected device output"):
            check(page)
    for leak in (challenge[:7], code[:7], code[:7].lower()):
        with pytest.raises(pytest.fail.Exception, match="unexpected device output"):
            check(body, leak)
    for sample in (raw, actor, mapping):
        prefix = hashlib.sha256(sample.encode()).hexdigest()[:7]
        for leak in (sample, sample[1:8], prefix, prefix.upper()):
            with pytest.raises(pytest.fail.Exception, match="private output detected"):
                check(body + leak.encode())
