"""Diagnostics at every changed Python boundary, including the clock fixture."""

import hashlib
import importlib
import json
import logging
from pathlib import Path
import secrets
import subprocess
from types import SimpleNamespace as Stub

from fastapi import HTTPException
import pytest

from test_m2_fix_redaction import attempt
from test_m2_policy import prepared
from test_m2_redaction import FILES
from test_mn01_review import home as installation
from test_secret_redaction_guard import scan

home = installation
FILES_CHANGED = {
    k: FILES[k]
    for k in (
        "injection m2 m2_engineer m2_runtime api.ai_steps api.engine api.outbox "
        "api.simulation workspace.staging"
    ).split()
}
FILES_CHANGED["workspace.provenance"] = FILES["workspace.staging"].with_name("provenance.py")
for module in ("m2_process", "test_m2_continuation", "test_m2_continuation_redaction"):
    FILES_CHANGED[module] = Path(__file__).with_name(module + ".py")


@pytest.mark.parametrize("name", FILES_CHANGED)
def test_continuation_ast(name):
    path = FILES_CHANGED[name]
    assert not scan(path, path.read_text())


def exercise(name, module, home, raw, mapping, monkeypatch):
    if name == "injection":
        path = prepared(home) / "trust.json"
        spec = json.loads(path.read_text())
        spec["new-node"]["renewal_public"] = raw + mapping
        path.write_text(json.dumps(spec))
        return module.isolated(home.ROOT, "node")
    if name in ("m2", "test_m2_continuation"):
        import m2

        def reject_target(*_):
            raise ValueError()

        monkeypatch.setattr(m2, "Target", reject_target)
    if name == "m2":
        monkeypatch.chdir(home.ROOT)
        monkeypatch.setattr(module, "console", Path.cwd)
        monkeypatch.setattr(
            module,
            "getpass",
            Stub(getpass=lambda *_: mapping, GetPassWarning=UserWarning),
        )
        return module.main(["renew"])
    if name == "workspace.staging":

        def reject(*_):
            raise ValueError(mapping)

        scope = Stub(role="relay", matches=reject)
        bad = Stub(owner_user_id=raw, org_id=raw)
        return module.extend(Stub(info=dict(scope=scope)), bad, bad, bad, bad, bad, "REVIEW", bad)
    if name == "workspace.provenance":
        event = dict(kind="DEVELOP", commits={raw: mapping}, tag=raw)
        run = Stub(
            workspace_snapshot=dict(execution=[event], staged=dict(tag=mapping)),
            node_id=raw,
        )
        monkeypatch.setattr(module, "trust", lambda _: dict(key=raw))
        return module.history(run, {raw: mapping})
    if name == "api.simulation":

        def stop(*_):
            raise ValueError()

        report = dict(ac_results=[dict(sanitized_screenshots=[raw])])
        return module.screenshot_evidence(
            Stub(get=lambda *_: None), Stub(id=mapping), report, {}, False, stop
        )
    if name == "test_m2_continuation":
        run = Stub(run=raw, root=home.ROOT, path="/" + mapping)
        return module.renew(run)
    if name == "test_m2_continuation_redaction":
        return module.exercise(
            "workspace.provenance",
            importlib.import_module("orchestrail_v2.workspace.provenance"),
            home,
            raw,
            mapping,
            monkeypatch,
        )
    return attempt(name, module, home, monkeypatch, raw, mapping)


@pytest.mark.parametrize("name", FILES_CHANGED)
def test_continuation_dynamic(name, home, monkeypatch, capfd, caplog):
    namespace = "orchestrail_v2." if "." in name else ""
    module = importlib.import_module(namespace + name)
    raw = secrets.token_urlsafe(36)
    actor = secrets.token_urlsafe(24)
    mapping = json.dumps({actor: secrets.randbelow(90000000) + 10000000})
    with caplog.at_level(logging.DEBUG):
        try:
            result = exercise(name, module, home, raw, mapping, monkeypatch)
        except (ValueError, HTTPException, subprocess.CalledProcessError) as error:
            result = (
                repr(error),
                str(error),
                error.args,
                getattr(error, "detail", None),
            )
        out, err = capfd.readouterr()
    rendered = repr((result, out, err, caplog.text, [r.args for r in caplog.records]))
    for marker in (raw, actor, mapping):
        fragments = [marker[i : i + 7] for i in range(len(marker) - 6)]
        fragments.append(hashlib.sha256(marker.encode()).hexdigest()[:7])
        if any(part in rendered for part in fragments):
            pytest.fail("private diagnostic", pytrace=False)
    if err or out != ("ok=false\n" if name == "m2" else ""):
        pytest.fail("unexpected diagnostic", pytrace=False)
