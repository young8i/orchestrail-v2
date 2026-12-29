"""No deployment access. Private configuration, static launchd and read-only probe contracts."""

import json
import os
from pathlib import Path
import plistlib
import runpy
import secrets
import stat
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from orchestrail_v2.api.app import create_app
from orchestrail_v2.infra import gitlab, preflight, runtime, storage

ACCESS = Path(__file__).resolve().parents[1] / "deploy/mn01/access"


def private(path, value):
    path.write_bytes(value if isinstance(value, bytes) else value.encode())
    path.chmod(0o600)


def test_pg_peer_map_uses_login_account_with_isolated_home(tmp_path, monkeypatch):
    import pwd

    root = tmp_path.resolve() / "Orchestrail196"
    root.mkdir(mode=0o700)
    (root / "data").mkdir(mode=0o700)
    folder = root / "deploy/mn01/access"
    folder.mkdir(parents=True)
    (folder / "edge.conf").write_bytes((ACCESS / "edge.conf").read_bytes())
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.chdir(root)
    account = SimpleNamespace(pw_dir=str(root.parent), pw_name="synthetic")
    monkeypatch.setattr(pwd, "getpwuid", lambda _: account)
    monkeypatch.setattr(sys, "argv", ["setup.py", "init"])
    previous = os.umask(0o077)
    try:
        runpy.run_path(str(ACCESS / "setup.py"), run_name="__main__")
    finally:
        os.umask(previous)
    assert (root / "data/pg_ident.conf").read_text().splitlines() == [
        "local196 synthetic ot196_" + role for role in ("owner", "api", "worker", "review")
    ]
    assert "ot196_review peer map=local196" in (root / "data/pg_hba.conf").read_text()


@pytest.mark.parametrize("role", ["api", "worker"])
def test_isolated_startup_never_cross_loads_identities(installation, role):
    # A clean interpreter is essential here. create_app() and NODE take their
    # defaults at import time. Substitute only the actual runtime endpoints.
    code = """
import os, sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import service, engineer197, direct197, uvicorn
root = Path.cwd()
service.ROOT = engineer197.APP = direct197.APP = root
service.PRIVATE = root / "private"
direct197.FLAG = root / "run/engineer-direct-197.enabled"
called = []
def api(app, **kwargs):
    from orchestrail_v2.infra.gitlab import LiveGitLab
    assert isinstance(app.state.pilot, LiveGitLab)
    assert app.state.session_factory.kw["info"] == {"pilot": app.state.pilot, "stage_gitlab": True}
    assert kwargs["uds"] == str(root / "run/api.sock")
    assert app.state.auth_policy["auth_mode"] == "oidc" and not app.state.sandbox
    assert not any(k.startswith("QUARANTINE_") for k in os.environ)
    app.state.pilot.http.close()
    called.append("api")
async def worker(factory, target):
    from orchestrail_v2.infra.storage import identity
    assert factory.kw["info"] == {"pilot": None, "stage_gitlab": True}
    assert target == "127.0.0.1:17233" and identity() == "CLEAN_"
    excluded = ("QUARANTINE_", "CLEAN_", "ORCHESTRAIL_GITLAB_", "ORCHESTRAIL_OIDC_")
    assert not any(k.startswith(excluded) for k in os.environ)
    called.append("worker")
with patch.object(uvicorn, "run", api), patch("orchestrail_v2.api.worker.serve", worker):
    service.main(sys.argv[2])
    assert called == [sys.argv[2]]
"""
    root = installation.root
    result = subprocess.run(
        [sys.executable, "-IB", "-c", code, str(ACCESS), role],
        cwd=root,
        timeout=20,
        capture_output=True,
        env=dict(PATH="/usr/bin:/bin:/usr/local/bin", HOME=str(root), TMPDIR=str(root / "tmp")),
    )
    assert result.returncode == 0


@pytest.fixture
def installation(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ACCESS.parent))
    monkeypatch.syspath_prepend(str(ACCESS))
    import service
    import injection

    root = tmp_path.resolve()
    monkeypatch.chdir(root)
    monkeypatch.setattr(service, "ROOT", root)
    monkeypatch.setattr(service, "PRIVATE", root / "private")
    setup = runpy.run_path(str(ACCESS / "setup.py"))
    folder = root / "deploy/mn01/access"
    folder.mkdir(parents=True)
    (folder / "edge.conf").write_bytes((ACCESS / "edge.conf").read_bytes())
    setup["services"](root)
    for name, ip in (("issuer", "127.0.0.1"), ("edge", "10.68.30.30")):
        setup["tls"](service.PRIVATE, name, ip)
    for key in ("state", "client"):
        private(service.PRIVATE / key, secrets.token_hex())
    infra = service.PRIVATE / "infra"
    private(infra / "runtime/ORCHESTRAIL_DOCKER_IMAGE", "sha256:" + "b" * 64)
    for role, prefix in (("clean", "CLEAN_"), ("review", "QUARANTINE_")):
        for name in injection.BUCKET_KEYS:
            private(infra / role / (prefix + name), secrets.token_hex())
    git = infra / "gitlab"
    projects = {
        k: dict(path="mall-core/" + k, id=i, bot=i + 2, token_id=i + 4)
        for i, k in enumerate(("order-api", "shop-web"), 1)
    }
    for name, value in {
        "USERS": json.dumps({"developer196": 7}),
        "PROJECTS": json.dumps(projects),
        "TOKEN_ORDER_API": secrets.token_hex(),
        "TOKEN_SHOP_WEB": secrets.token_hex(),
        "OBSERVER_ORDER_API": secrets.token_hex(),
        "OBSERVER_SHOP_WEB": secrets.token_hex(),
        "CA_BUNDLE": (service.PRIVATE / "issuer-ca.pem").read_bytes(),
    }.items():
        private(git / (injection.GIT + name), value)
    with patch.dict(os.environ, {"PATH": "/untrusted"}, clear=True):
        yield SimpleNamespace(root=root, service=service, setup=setup, infra=infra, git=git)


def test_topology_tls_and_per_service_injection(installation):
    x = installation
    expected = {"api", "worker", "review", "web", "issuer", "db"}
    assert {p.stem for p in x.root.glob("*.plist")} == expected
    for path in x.root.glob("*.plist"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        data = plistlib.loads(path.read_bytes())
        assert data["Umask"] == 0o077
        argv = data["ProgramArguments"]
        assert argv[:3] == ["/usr/bin/env", "-i", "PATH=/usr/bin:/bin:/usr/local/bin"]
        assert not any("SECRET" in a or "TOKEN" in a for a in argv)
    manager = ACCESS / "manage"
    subprocess.run(["/bin/sh", "-n", str(manager)], check=True)
    assert manager.read_text().count("db issuer review api worker web") == 2
    assert "web worker api review issuer db" in manager.read_text()
    edge = (x.root / "edge.conf").read_text()
    assert "review.sock" in edge and "GET:/v2/quarantine/" in edge
    assert all(term not in edge for term in ("ingest", "replaced", "/check"))
    x.setup["checked_tls"](x.root)
    with patch.dict(os.environ):
        x.service.configure("api")
        assert os.environ["PATH"] == "/usr/bin:/bin:/usr/local/bin"
        assert os.environ["ORCHESTRAIL_STORAGE_ROLE"] == "normal"
        assert "/run/review.sock" in os.environ["ORCHESTRAIL_REVIEW_SOCKET"]
        assert "CLEAN_SECRET_KEY" in os.environ and "ORCHESTRAIL_OIDC_CLIENT_SECRET" in os.environ
        assert not any(k.startswith("QUARANTINE_") for k in os.environ)
        git = gitlab.LiveGitLab()
        with git.http:
            assert git.users == {"developer196": 7} and git.admin_check == "statistics-403"
            assert git.service.ca == str(x.git / "ORCHESTRAIL_GITLAB_CA_BUNDLE")
            assert git.observer("order-api") != git.observer("shop-web")
    with patch.dict(os.environ):
        x.service.configure("worker")
        assert os.environ["ORCHESTRAIL_TEMPORAL_TASK_QUEUE"] == "orchestrail-196"
        assert os.environ["ORCHESTRAIL_DOCKER_IMAGE"] == "sha256:" + "b" * 64
        assert "CLEAN_ACCESS_KEY" in os.environ
        assert not any(
            k.startswith(("ORCHESTRAIL_GITLAB", "ORCHESTRAIL_OIDC", "QUARANTINE_"))
            for k in os.environ
        )
        with patch.object(storage, "_worker_keys", None):
            storage.isolate_worker()
            assert not any(k.startswith("CLEAN_") for k in os.environ)
            assert storage.identity() == "CLEAN_"
            os.environ["QUARANTINE_SECRET_KEY"] = ""
            with pytest.raises(ValueError):
                storage.client()
    with patch.dict(os.environ):
        x.service.configure("review")
        assert storage.restricted()
        assert "ot196_review" in os.environ["ORCHESTRAIL_DATABASE_URL"]
        assert storage.identity() == "QUARANTINE_"
        assert not any(
            k.startswith(
                (
                    "ORCHESTRAIL_GITLAB",
                    "ORCHESTRAIL_OIDC",
                    "CLEAN_",
                    "ORCHESTRAIL_AI",
                    "ORCHESTRAIL_TEMPORAL",
                    "ORCHESTRAIL_DOCKER",
                )
            )
            for k in os.environ
        )
    private(x.root / "private/edge.key", (x.root / "private/issuer.key").read_bytes())
    with pytest.raises(ValueError):
        x.setup["checked_tls"](x.root)


@pytest.mark.parametrize(
    "key",
    [
        "ORCHESTRAIL_GITLAB_USERS",
        "PGHOST",
        "CLEAN_ACCESS_KEY",
        "QUARANTINE_SECRET_KEY",
        "DOCKER_HOST",
        "GIT_CONFIG_GLOBAL",
        "HTTP_PROXY",
        "aws_access_key_id",
        "OT190_SUBJECT",
    ],
)
def test_inherited_config_never_reaches_a_service(installation, key):
    os.environ[key] = ""
    before = dict(os.environ)
    for role in ("api", "worker", "review"):
        with pytest.raises(ValueError):
            installation.service.configure(role)
    assert dict(os.environ) == before


@pytest.mark.parametrize(
    "fault",
    [
        "symlink",
        "hardlink",
        "group",
        "directory",
        "no-traverse",
        "mixed",
        "unknown",
        "missing",
        "ca",
        "mapping",
        "mutable-image",
        "duplicate",
        "namespace",
        "observer",
    ],
)
def test_invalid_files_fail_before_any_injection(installation, fault):
    x = installation
    before = dict(os.environ)
    source = x.infra / "clean/CLEAN_ACCESS_KEY"
    if fault in ("symlink", "hardlink"):
        source.unlink()
        target = x.infra / "clean/CLEAN_SECRET_KEY"
        (source.symlink_to if fault == "symlink" else source.hardlink_to)(target)
    elif fault == "group":
        source.chmod(0o640)
    elif fault in ("directory", "no-traverse"):
        x.infra.chmod(0o750 if fault == "directory" else 0o600)
    elif fault in ("mixed", "unknown"):
        private(
            source.parent / ("QUARANTINE_ACCESS_KEY" if fault == "mixed" else "extra"),
            secrets.token_hex(),
        )
    elif fault == "missing":
        source.unlink()
    elif fault == "ca":
        private(x.git / "ORCHESTRAIL_GITLAB_CA_BUNDLE", "invalid")
    elif fault in ("mapping", "duplicate"):
        value = '{"developer196":1,"developer196":2}' if fault == "duplicate" else '{"other":3}'
        private(x.git / "ORCHESTRAIL_GITLAB_USERS", value)
    elif fault == "mutable-image":
        private(x.infra / "runtime/ORCHESTRAIL_DOCKER_IMAGE", "latest")
    elif fault == "namespace":
        private(x.infra / "runtime/ORCHESTRAIL_TEMPORAL_TASK_QUEUE", "shared")
    else:
        private(x.git / "ORCHESTRAIL_GITLAB_OBSERVER", secrets.token_hex())
    with pytest.raises((OSError, ValueError)):
        x.service.configure("api")
    assert dict(os.environ) == before
    x.infra.chmod(0o700)


def test_seven_cli_checks_and_eight_admin_rows(installation, monkeypatch, capsys):
    x = installation
    import check197

    monkeypatch.setattr(check197.launcher, "APP", x.root)
    monkeypatch.setattr(check197.service, "ROOT", x.root)
    monkeypatch.setattr(check197.service, "PRIVATE", x.root / "private")
    import direct197

    monkeypatch.setattr(direct197, "FLAG", x.root / "run/disabled")
    from orchestrail_v2.ai.drivers import engineer

    monkeypatch.setattr(engineer, "bind_native", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["check197", "--json"])
    for name, (mode, keys, _) in preflight.PROBES.items():
        if name != "gitlab":
            monkeypatch.setitem(preflight.PROBES, name, (mode, keys, lambda: True))
    calls = []

    def verified(self, key, user):
        calls.append((key, user))
        return True

    monkeypatch.setattr(gitlab.LiveGitLab, "verify", verified)
    assert check197.main() == 0
    raw = capsys.readouterr().out
    report = json.loads(raw)
    assert len(report) == 7 and set(report) == set(preflight.PROBES)
    assert all(row["status"] == "READY" for row in report.values())
    assert len(calls) == 2 and {u for _, u in calls} == {"developer196"}
    assert report["ai_executor"]["mode"] == "CLI_AGENT"
    marker = os.environ["ORCHESTRAIL_GITLAB_TOKEN_ORDER_API"]

    def failure(*args):
        raise RuntimeError(marker)

    monkeypatch.setattr(gitlab.LiveGitLab, "verify", failure)
    assert preflight.main() == 1
    failed = capsys.readouterr().out
    assert json.loads(failed)["gitlab"]["status"] != "READY"
    del os.environ["ORCHESTRAIL_OIDC_ISSUER"]
    app = create_app("sqlite://", env="test", allow_sandbox_auth=True)
    with TestClient(app) as c:
        url = "/v2/admin/infra-readiness"
        assert (
            c.get(url, headers={"X-Actor-Id": "wang"}).json()["error"]["code"] == "ROLE_FORBIDDEN"
        )
        res = c.get(url, headers={"X-Actor-Id": "ops"})
        checks = res.json()["components"]
        assert set(checks) == set(report) - {"postgres"} | {"execution_node", "browser_runner"}
        assert checks["execution_node"]["mode"] == "LOCAL_TICK"
        assert checks["browser_runner"]["mode"] == "PLAYWRIGHT_DEFAULT"
        for key in ("execution_node", "browser_runner"):
            assert checks[key]["status"] == "NOT_CONFIGURED"
            assert set(checks[key]) == {"summary", "mode", "status", "checked_at"}
        assert res.json()["overall_status"] == "DEGRADED"
        health = c.get("/v2/health").json()
        assert health["default_delivery_mode"] == "SIMULATION"
        assert health["dispatch_mode"] == "LOCAL_TICK" and health["available_browser_runners"] == []
    for secret in (marker, os.environ["CLEAN_SECRET_KEY"], str(x.root), "127.0.0.1"):
        assert secret not in raw + failed + res.text + str(health)


def test_docker_digest_check_and_sanitized_subprocess(installation, monkeypatch):
    installation.service.configure("worker")
    image = os.environ["ORCHESTRAIL_DOCKER_IMAGE"]
    seen = []

    def docker(argv, **kwargs):
        assert set(kwargs["env"]) == {"PATH", "HOME"}
        seen.append(argv)
        return SimpleNamespace(
            returncode=0, stdout=(b"28.0" if "version" in argv else image.encode())
        )

    monkeypatch.setattr(subprocess, "run", docker)
    assert preflight.docker()
    os.environ["ORCHESTRAIL_DOCKER_IMAGE"] = "sha256:" + "c" * 64
    assert not preflight.docker()
    os.environ["ORCHESTRAIL_DOCKER_IMAGE"] = "latest"
    with pytest.raises(ValueError):
        preflight.docker()
    assert len(seen) == 4 and all(cmd[0] == "docker" for cmd in seen)
    assert runtime.DockerRuntimeAdapter("e" * 32, "f" * 32, image).image == image
