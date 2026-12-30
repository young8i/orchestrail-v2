"""R-2 private values are never diagnostic data, even on failed I/O."""

import ast
import json
import logging
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import httpx
import pytest

from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.infra import preflight
from orchestrail_v2.infra.gitlab import GenericGitLabAdapter
from orchestrail_v2.infra.gitlab_transition import load_projects
from orchestrail_v2.workspace import git
from test_generic_gitlab_server import REPO, PROJECT, TARGETS, server as loopback
from test_secret_redaction import FAKES, KEYS, PERSON, UID, failure, safe
from test_secret_redaction_guard import ROOT, scan

server = loopback


@pytest.fixture
def installation(server, monkeypatch, caplog, capsys):
    server.setup()
    path = server.folder / "project.json"
    config = json.loads(path.read_text())
    config["users"] = {PERSON: UID}
    path.write_text(json.dumps(config))
    for index, role in enumerate(("delivery", "observer")):
        (server.folder / (role + "." + REPO)).write_text(FAKES[KEYS[index]])
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR", str(server.private))
    caplog.set_level(logging.DEBUG)
    projects = load_projects(server.private)
    adapter = GenericGitLabAdapter(projects[PROJECT])

    def capture(*extra):
        captured = capsys.readouterr()
        safe(captured.out, captured.err, caplog.text, *extra)

    with adapter.http:
        capture(projects, projects[PROJECT], adapter.protection, adapter._pairs, adapter.users)
        yield adapter, capture


@pytest.mark.parametrize("fault", ["timeout", "transport", "json", "redirect", "denied"])
def test_gitlab_private_requests(installation, monkeypatch, fault):
    adapter, capture = installation
    seen = []

    def send(client, request, **kwargs):
        seen.append(
            request.headers.get("PRIVATE-TOKEN") == FAKES[KEYS[1]]
            and not client.trust_env
            and not client.follow_redirects
            and kwargs.get("follow_redirects") is False
        )
        safe(request, request.url)
        logging.getLogger("httpcore.http11").debug("%s", repr(FAKES))
        logging.getLogger("httpx").error("%s", PERSON)
        if fault == "timeout":
            raise httpx.ConnectTimeout(repr(FAKES), request=request)
        if fault == "transport":
            raise ValueError(repr(FAKES))
        return httpx.Response(
            {"json": 200, "denied": 403, "redirect": 307}[fault],
            request=request,
            headers={"Set-Cookie": "data=" + FAKES["COOKIE"], "Location": FAKES["PASSWORD"]},
            content=repr(FAKES).encode(),
        )

    monkeypatch.setattr(httpx.Client, "send", send)
    with pytest.raises((ValueError, httpx.HTTPError, RuntimeError)) as caught:
        adapter.verify(REPO, PERSON)
    probe = preflight.check("gitlab")
    assert probe.status != "READY" and seen and all(seen)
    assert caught.value.__context__ is None
    capture(failure(caught.value), probe.model_dump_json())


@pytest.mark.parametrize("fault", ["timeout", "stderr", "os", "decode"])
def test_private_child_output_and_cleanup(installation, server, monkeypatch, fault):
    adapter, capture = installation
    helpers = []
    seen = []

    def child(cmd, **kwargs):
        safe(cmd)
        if "config" in cmd:
            return SimpleNamespace(stdout="core.bare")
        env = kwargs["env"]
        helper = Path(env["GIT_ASKPASS"])
        helpers.append(helper)
        safe(repr(env), helper.read_text(), Path(env["OT_READER"]).read_text())
        seen.append(
            env["OT_PASS"] == FAKES[KEYS[0]]
            and env["GIT_CONFIG_GLOBAL"] == os.devnull
            and env["GIT_ALLOW_PROTOCOL"] == "http"
            and not any(key.lower().endswith("_proxy") for key in env)
            and "http.followRedirects=false" in cmd
            and "http.proxy=" in cmd
            and "http.sslVerify=true" in cmd
            and kwargs["shell"] is False
        )
        if fault == "timeout":
            raise subprocess.TimeoutExpired(
                [*cmd, repr(FAKES)], 1, output=repr(FAKES), stderr=repr(FAKES)
            )
        if fault == "os":
            raise OSError(repr(FAKES))
        if fault == "decode":
            raise UnicodeError(repr(FAKES))
        return SimpleNamespace(
            returncode=1, stdout=repr(FAKES).encode(), stderr=repr(FAKES).encode()
        )

    monkeypatch.setattr(subprocess, "run", child)
    with pytest.raises((subprocess.TimeoutExpired, OSError, RuntimeError)) as caught:
        adapter.service.fetch_branch(server.root, REPO, target=TARGETS[REPO])
    assert seen == [True] and not helpers[0].exists()
    assert caught.value.__context__ is None
    capture(failure(caught.value))


@pytest.mark.parametrize("family", ["darwin", "linux", "windows"])
def test_askpass_platform_layout(tmp_path, monkeypatch, family):
    windows = family == "windows"
    platform = SimpleNamespace(
        name="nt" if windows else "posix",
        devnull="nul" if windows else os.devnull,
        environ=PrivateDict(
            PATH=os.environ["PATH"],
            SystemRoot="system",
            HTTP_PROXY=FAKES["COOKIE"],
            https_proxy=FAKES["PASSWORD"],
            ALL_PROXY=FAKES["PASSWORD"],
            NO_PROXY="*",
        ),
    )
    monkeypatch.setattr(git, "os", platform)
    with git.askpass(tmp_path, PrivateDict(username=PERSON, password=FAKES[KEYS[0]])) as env:
        helper, reader = (Path(env[k]) for k in ("GIT_ASKPASS", "OT_READER"))
        assert helper.name == ("read.cmd" if windows else "read")
        assert env["GIT_CONFIG_GLOBAL"] == platform.devnull and env["GIT_TERMINAL_PROMPT"] == "0"
        assert not any(k.lower().endswith("_proxy") for k in env)
        assert bool(env.get("SystemRoot")) == windows
        safe(helper.read_text(), reader.read_text(), env)
        if os.name != "nt":
            assert (helper.stat().st_mode & 0o777, reader.stat().st_mode & 0o777) == (0o700, 0o600)
        if not windows and os.name != "nt":
            for prompt, key in (
                ("Username for host", "OT_LOGIN"),
                ("Password for host", "OT_PASS"),
            ):
                result = subprocess.run(
                    [str(helper), prompt], env=env, capture_output=True, timeout=4
                )
                correct = result.stdout == (env[key] + "\n").encode()
                assert result.returncode == 0 and not result.stderr and correct
    assert not env and not helper.parent.exists()


def test_corrupt_private_installation_is_opaque(installation, server):
    _, capture = installation
    (server.folder / "project.json").write_text(repr(FAKES))
    with pytest.raises(ValueError) as item:
        load_projects(server.private)
    assert item.value.__context__ is None
    probe = preflight.check("gitlab")
    assert probe.status == "DEGRADED"
    capture(failure(item.value), probe.model_dump_json())


def test_r2_diagnostics_and_git_process_boundaries():
    src = ROOT / "src/orchestrail_v2"
    paths = [
        *(
            src / "api" / (name + ".py")
            for name in (
                "auth",
                "pilot",
                "ledger",
                "delivery_real",
                "simulation",
                "acceptance",
                "local_gitlab",
                "outbox",
                "execution",
            )
        ),
        *(src / "infra" / (name + ".py") for name in ("gitlab", "gitlab_transition", "preflight")),
        *(ROOT / "deploy/mn01/access" / (name + ".py") for name in ("service", "injection")),
        src / "delivery/builtin_gitlab.py",
        src / "workspace/git.py",
        *(src / "runner").glob("*.py"),
    ]
    for path in paths:
        source = path.read_text()
        assert not scan(path, source), path.name
        if path.name in ("builtin_gitlab.py", "git.py"):
            calls = [
                ast.unparse(n.func) for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
            ]
            assert "run_child" in calls
            assert not any(
                c.startswith("subprocess.")
                and c.split(".")[-1]
                in (
                    "run",
                    "Popen",
                    "call",
                    "check_output",
                    "check_call",
                )
                for c in calls
            )
            assert "http.followRedirects=false" in source and "os.devnull" in source
