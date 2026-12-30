import json
import os
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from types import SimpleNamespace
import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from orchestrail_v2.api.app import create_app
from orchestrail_v2.api import lab
from orchestrail_v2.infra import preflight as pf, storage, runtime, identity, gitlab
from orchestrail_v2.delivery.port import RepoDeliveryRequest


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in list(os.environ):
        if k.startswith(("ORCHESTRAIL_", "CLEAN_", "QUARANTINE_")):
            monkeypatch.delenv(k)


def configure(mp, **kw):
    for k, v in kw.items():
        mp.setenv("ORCHESTRAIL_" + k, v)


@pytest.fixture
def wire(monkeypatch):
    secret = secrets.token_hex()
    observer = secrets.token_hex()
    policy = dict(active=True, revoked=False, scopes=["api", "write_repository"], id=9, user_id=2)
    rules = dict(
        name="main",
        merge_access_levels=[{"access_level": 40}],
        push_access_levels=[{"access_level": 0}],
    )
    routes = {
        "personal_access_tokens/self": policy,
        "projects/1/access_tokens/9": dict(policy, access_level=30),
        "user": dict(bot=True, state="active", id=2, is_admin=False),
        "users/3": dict(id=3, bot=False, state="active"),
        "users/2": dict(id=2, is_admin=False, state="active"),
        "projects/1": dict(id=1, path_with_namespace="a/b", archived=False, default_branch="main"),
        "projects/1/repository/branches/main": dict(protected=True, can_push=False),
        "projects/1/protected_branches": [rules],
        **{
            f"projects/1/members/all/{uid}": dict(id=uid, state="active", access_level=30)
            for uid in (2, 3)
        },
    }
    items = []
    objects = {}
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body=b""):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_GET(self):
            if not self.path.startswith("/api/"):
                return self.s3()
            key = self.path.split("?")[0][8:]
            if (
                key == "personal_access_tokens/self"
                and self.headers.get("PRIVATE-TOKEN") == observer
            ):
                return self.reply(
                    200,
                    json.dumps(
                        dict(active=True, revoked=False, scopes=["read_api"], user_id=6)
                    ).encode(),
                )
            auth = (
                observer
                if any(
                    k in key
                    for k in ("access_tokens/9", "members/all", "users/", "protected_branches")
                )
                else secret
            )
            if self.headers.get("PRIVATE-TOKEN") != auth:
                return self.reply(403)
            return self.reply(
                200,
                json.dumps(items if key.endswith("merge_requests") else routes[key]).encode(),
            )

        def do_POST(self):
            if self.headers.get("PRIVATE-TOKEN") != secret:
                return self.reply(403)
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            items.append(
                dict(
                    payload,
                    iid=7,
                    source_project_id=1,
                    target_project_id=1,
                    sha="f" * 40,
                    state="opened",
                )
            )
            time.sleep(0.4)
            self.close_connection = True

        def s3(self):
            role = "clean" if "Credential=clean/" in self.headers["Authorization"] else "quarantine"
            calls.append((role, self.command, self.path))
            if (
                not self.path.startswith("/evidence-" + role + "/")
                and self.path != "/evidence-" + role
            ):
                return self.reply(403)
            if self.command == "PUT":
                objects[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            return self.reply(200, objects[self.path] if self.command == "GET" else b"")

        do_PUT = do_HEAD = s3

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        host = f"127.0.0.1:{server.server_port}"
        configure(
            monkeypatch,
            GITLAB_BASE_URL="https://gitlab.invalid",
            GITLAB_PROJECTS=json.dumps({"order-api": dict(id=1, bot=2, token_id=9, path="a/b")}),
            GITLAB_USERS='{"wang":3}',
            GITLAB_TOKEN_ORDER_API=secret,
            GITLAB_OBSERVER=observer,
            MINIO=host,
            MINIO_TLS="false",
        )
        try:
            yield SimpleNamespace(**locals())
        finally:
            server.shutdown()


def live(wire):
    origin = "http://" + wire.host
    git = gitlab.LiveGitLab(
        origin=origin, transport_policy="CONTROLLED_INTRANET_HTTP", controlled_http_origin=origin
    )
    git.http.close()
    git.http = git.service._http = httpx.Client(timeout=0.2, trust_env=False, follow_redirects=False)
    return git


def test_v4_receipt(wire, monkeypatch, capsys):
    git = live(wire)
    monkeypatch.setattr(gitlab, "LiveGitLab", lambda: git)
    assert pf.check("gitlab").status == "READY"
    git.http = git.service._http = httpx.Client(timeout=0.2, trust_env=False)
    req = RepoDeliveryRequest(
        "d",
        "t",
        "r",
        "order-api",
        "",
        "",
        "a/b",
        "orchestrail/x",
        "main",
        "f" * 40,
        "test",
        "result",
    )
    with pytest.raises(httpx.ReadTimeout):
        git.perform(req, "MR", None)
    assert git.service.reconcile_repo(req).mr_ref == "!7"
    assert len(wire.items) == 1
    wire.rules["merge_access_levels"] = [dict(access_level=30)]
    git.http = httpx.Client(timeout=1, trust_env=False)
    assert pf.check("gitlab").status == "DEGRADED"
    assert wire.secret not in str(capsys.readouterr())


@pytest.mark.parametrize(
    "path,change",
    [
        ("user", dict(is_admin=True)),
        ("user", dict(bot=False)),
        ("projects/1/access_tokens/9", dict(user_id=3)),
        ("projects/1/members/all/2", dict(access_level=40)),
        ("projects/1/members/all/3", dict(access_level=10)),
        (
            "personal_access_tokens/self",
            dict(scopes=["api", "write_repository", "read_user"]),
        ),
        ("projects/1/repository/branches/main", dict(can_push=True)),
        ("projects/1", dict(id=4)),
    ],
)
def test_denied(wire, path, change):
    wire.routes[path].update(change)
    with pytest.raises(HTTPException) as err:
        live(wire).credentials("order-api", "wang")
    assert err.value.status_code == 422 and err.value.detail["code"] == "REAL_DELIVERY_NOT_ENABLED"
    assert wire.secret not in str(err.value)


def test_askpass(wire, tmp_path, monkeypatch):
    import subprocess

    git = gitlab.LiveGitLab()
    git.service.ca = str(tmp_path / "ca")
    helper = []

    def invoke(cmd, **kw):
        if "config" in cmd:
            return SimpleNamespace(stdout="core.bare")
        env = kw["env"]
        path = Path(env["GIT_ASKPASS"])
        helper.append(path)
        assert env["GIT_SSL_CAINFO"] == git.service.ca and env["GIT_ALLOW_PROTOCOL"] == "https"
        assert (
            wire.secret not in repr(cmd) + path.read_text() and path.stat().st_mode & 0o777 == 0o700
        )
        raise subprocess.TimeoutExpired(cmd, 2)

    monkeypatch.setattr(subprocess, "run", invoke)
    with pytest.raises(subprocess.TimeoutExpired):
        git.service.fetch_main(tmp_path, "order-api")
    assert not helper[0].exists()


def test_storage(wire, monkeypatch):
    key = "a" * 32
    original = secrets.token_bytes()

    def role(mp, name):
        for k in ("ACCESS_KEY", "SECRET_KEY"):
            mp.setenv(
                name.upper() + "_" + k,
                name if k == "ACCESS_KEY" else secrets.token_hex(),
            )
        configure(mp, STORAGE_ROLE="review" if name == "quarantine" else "normal")

    def send(method, path, data=None):
        assert path == "/ingest/" + key
        with monkeypatch.context() as mp:
            for k in ("CLEAN_ACCESS_KEY", "CLEAN_SECRET_KEY"):
                mp.delenv(k)
            role(mp, "quarantine")
            lab.blob(storage.RESTRICTED, key, data)
            assert lab.blob(storage.RESTRICTED, key) == original

    role(monkeypatch, "clean")
    monkeypatch.setattr(storage, "bridge", send)
    lab.blob(storage.CLEAN, key, b"safe")
    lab.blob(storage.RESTRICTED, key, original)
    assert lab.blob(storage.CLEAN, key) == b"safe"
    with pytest.raises(RuntimeError):
        lab.blob(storage.RESTRICTED, key)
    assert len(wire.calls) == 4
    assert all(path.startswith("/evidence-" + role + "/") for role, _, path in wire.calls)
    monkeypatch.setenv("QUARANTINE_SECRET_KEY", secrets.token_hex())
    with pytest.raises(ValueError):
        storage.client()


def test_runtime(monkeypatch):
    calls = []

    def command(*args, **kw):
        calls.append(args)
        return "127.0.0.1:31000"

    monkeypatch.setattr(runtime, "docker", command)
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: SimpleNamespace(content=b"ok"))
    image = "sha256:" + "a" * 64
    configure(monkeypatch, DOCKER_IMAGE=image)
    files = {"/": b"ok", "/api/order": b"snapshot"}
    for run in ("a" * 32, "b" * 32):
        with lab.serve("f" * 32, files, run=run, keep=True) as url:
            assert url == "http://127.0.0.1:31000"
        assert calls[0][-1] == "net-run-" + run
        assert {"65534:65534", "127.0.0.1::8080", "--read-only", image} <= set(calls[1])
        calls.clear()
        with lab.serve("f" * 32, files, run=run, existing=True):
            pass
        assert len(calls) == 1 and calls[0][0] == "port"
        with pytest.raises(ValueError):
            with lab.serve("f" * 32, files, run=run):
                raise ValueError()
        assert calls[-2][0] == "rm" and calls[-1][:2] == ("network", "rm")
        calls.clear()


def test_admin():
    with TestClient(create_app("sqlite://", env="test", allow_sandbox_auth=True)) as c:
        assert c.get("/v2/health").json()["auth_mode"] == "sandbox"
        path = "/v2/admin/infra-readiness"
        assert c.get(path).status_code == 401
        assert c.get(path, headers={"X-Actor-Id": "wang"}).status_code == 403
        result = c.get(path, headers={"X-Actor-Id": "audit"}).json()
        assert set(result) == {"overall_status", "mode", "checked_at", "summary", "components"}
        assert result["overall_status"] == "NOT_CONFIGURED"
        for actor in ("manager", "ops", "admin"):
            assert c.get(path, headers={"X-Actor-Id": actor}).status_code == 200
        data = result["components"]
        assert set(data) == set(pf.PROBES) - {"postgres"}
        ai=data.pop("ai_executor")
        assert set(ai)=={"status","mode","summary","checked_at"}
        assert ai["status"]=="READY" and ai["mode"]=="DETERMINISTIC"
        assert set(data)=={"docker","minio","gitlab","temporal","oidc"}
        assert all(
            set(v) == {"status", "mode", "summary", "checked_at"}
            and v["status"] == "NOT_CONFIGURED"
            for v in data.values()
        )


def test_report(monkeypatch, capsys):
    secret = secrets.token_hex()
    configure(monkeypatch, GITLAB_BASE_URL="https://user:" + secret + "@invalid")
    for argv in (["probe"], ["probe", "--json"]):
        monkeypatch.setattr(sys, "argv", argv)
        assert pf.main() == 1
        output = capsys.readouterr().out
        assert secret not in output and output.count("NOT_CONFIGURED") == 6
    monkeypatch.setattr(pf, "LIMIT", 0.02)
    monkeypatch.setitem(pf.PROBES, "postgres", ("PG16", "GITLAB_BASE_URL", lambda: time.sleep(0.1)))
    assert pf.check("postgres").status == "UNREACHABLE"
    for name in pf.PROBES:
        monkeypatch.setitem(pf.PROBES, name, ("stub", "GITLAB_BASE_URL", lambda: True))
    monkeypatch.setenv("CLEAN_ACCESS_KEY", secret)
    monkeypatch.setenv("CLEAN_SECRET_KEY", secret)
    assert pf.main() == 0
    assert secret not in capsys.readouterr().out


def test_oidc(monkeypatch):
    configure(
        monkeypatch,
        OIDC_ROLE_CLAIM="groups",
        OIDC_ROLE_MAP='{"dev":"DEVELOPER"}',
        OIDC_ISSUER="https://id.invalid",
        OIDC_CALLBACK_URL="https://app.invalid/v2/auth/oidc/callback",
        OIDC_STATE_SECRET=secrets.token_hex(),
    )
    claims = dict(groups=["dev", "OPS"], org_id="company")
    assert identity.permits(claims, "company", ["DEVELOPER"])
    assert not identity.permits(claims, "company", ["OPS"])
    assert not identity.permits(claims, "other", ["DEVELOPER"])
    assert identity.settings().endswith("/.well-known/openid-configuration")
    configure(monkeypatch, OIDC_CALLBACK_ALLOWLIST="https://other.invalid")
    with pytest.raises(ValueError):
        identity.settings()


def test_temporal_worker(monkeypatch):
    import asyncio
    from temporalio import client, worker
    from orchestrail_v2.api.worker import serve

    configure(monkeypatch, TEMPORAL_NAMESPACE="pilot", TEMPORAL_TASK_QUEUE="pilot-runner")
    calls = []

    class Fake:
        async def start_workflow(self, method, queue, **kw):
            calls.append((queue, kw))

        async def run(self):
            calls.append("running")

    async def connect(address, namespace):
        calls.append((address, namespace))
        return Fake()

    def create(conn, **kw):
        assert [f.__name__ for f in kw["activities"]] == ["pending", "advance"]
        assert kw["task_queue"] == "pilot-runner"
        return Fake()

    monkeypatch.setattr(client.Client, "connect", connect)
    monkeypatch.setattr(worker, "Worker", create)
    asyncio.run(serve(None, "127.0.0.1:7233"))
    assert calls == [
        ("127.0.0.1:7233", "pilot"),
        ("pilot-runner", dict(id="pilot-runner", task_queue="pilot-runner")),
        "running",
    ]


def test_snapshot_image(monkeypatch):
    from orchestrail_v2.api import lifecycle as life
    from orchestrail_v2.api.control import fingerprint
    from orchestrail_v2.persistence import models as m

    run = "d" * 32
    image = "sha256:" + "e" * 64
    configure(monkeypatch, DOCKER_IMAGE="sha256:" + "c" * 64)
    monkeypatch.setattr(life.e, "online", lambda *a: True)
    files = {"/": b"page", "/api/order": b"fixed"}
    monkeypatch.setattr(life.e, "files", lambda *a: files)
    commits = {"order-api": "a" * 40}
    data = dict(manifest=life.manifest(run, commits, image), shared=False, run=run)
    lease = SimpleNamespace(
        id="b" * 32,
        snapshot_manifest_ref="snap://xyz",
        run_id=run,
        task_id="t",
        node_id=life.e.NODE,
        tested_commits_hash=fingerprint(commits),
    )
    lease.endpoint_token_hash = fingerprint([lease.id, lease.snapshot_manifest_ref, data])
    rows = {
        m.PilotRecord: SimpleNamespace(data=data, kind="SNAPSHOT", task_id="t"),
        m.TaskRunRow: SimpleNamespace(id=run),
        m.TaskRow: SimpleNamespace(project_id="p"),
        m.ProjectRow: SimpleNamespace(admission={}),
    }
    db = SimpleNamespace(get=lambda cls, key: rows[cls])
    assert life.restore(db, lease) == files and life.snapshot_image(db, lease) == image
    rows[m.ProjectRow].admission["shared_external_db"] = True
    with pytest.raises(HTTPException) as err:
        life.restore(db, lease)
    assert err.value.status_code == 422
    rows[m.ProjectRow].admission.clear()
    data["manifest"] = life.manifest(run, commits, os.environ["ORCHESTRAIL_DOCKER_IMAGE"])
    with pytest.raises(HTTPException) as err:
        life.restore(db, lease)
    assert err.value.detail["code"] == "SNAPSHOT_RESTORE_UNAVAILABLE"


def test_missing_admin_requires_positive_evidence(wire):
    del wire.routes["user"]["is_admin"]
    git = live(wire)
    assert git.verify("order-api", "wang")
    del wire.routes["users/2"]["is_admin"]
    with pytest.raises(HTTPException) as err:
        git.credentials("order-api", "wang")
    assert err.value.status_code == 422


def test_preflight_pg16(cluster, monkeypatch):
    _, env = cluster
    monkeypatch.setenv("ORCHESTRAIL_DATABASE_URL", env["ORCHESTRAIL_DATABASE_URL"])
    assert pf.check("postgres").status == "READY"


def test_readonly_s3_probe(wire, monkeypatch):
    for key in ("ACCESS_KEY", "SECRET_KEY"):
        monkeypatch.setenv("CLEAN_" + key, "clean" if key == "ACCESS_KEY" else secrets.token_hex())
    configure(monkeypatch, REVIEW_SOCKET="test")

    def restricted_probe(method, path):
        assert (method, path) == ("GET", "/check")
        with monkeypatch.context() as mp:
            configure(mp, STORAGE_ROLE="review")
            for k in ("ACCESS_KEY", "SECRET_KEY"):
                mp.delenv("CLEAN_" + k)
                mp.setenv(
                    "QUARANTINE_" + k, "quarantine" if k == "ACCESS_KEY" else secrets.token_hex()
                )
            return SimpleNamespace(status_code=204 if storage.check() else 503)

    monkeypatch.setattr(storage, "bridge", restricted_probe)
    assert pf.check("minio").status == "READY"
    assert len(wire.calls) == 6 and all(method == "HEAD" for _, method, _ in wire.calls)


def test_discovery(monkeypatch):
    issuer = "https://issuer.invalid"
    configure(
        monkeypatch,
        OIDC_ISSUER=issuer,
        OIDC_STATE_SECRET=secrets.token_hex(),
        OIDC_CLIENT_ID="client",
        OIDC_CLIENT_SECRET=secrets.token_hex(),
        OIDC_CALLBACK_URL="https://app.invalid/v2/auth/oidc/callback",
    )
    metadata = dict(
        issuer=issuer,
        authorization_endpoint=issuer + "/auth",
        token_endpoint=issuer + "/token",
        jwks_uri=issuer + "/keys",
    )

    def fetch(url, **kw):
        assert url == issuer + "/.well-known/openid-configuration"
        return httpx.Response(200, request=httpx.Request("GET", url), json=metadata)

    monkeypatch.setattr(httpx, "get", fetch)
    assert pf.check("oidc").status == "READY"
    metadata["issuer"] += "--invalid"
    assert pf.check("oidc").status == "DEGRADED"


def test_mn01_denial_is_live_and_scoped(wire, monkeypatch):
    git = live(wire)
    principal, observed = wire.routes["user"], wire.routes["users/2"]
    del principal["is_admin"], observed["is_admin"]
    with pytest.raises(ValueError, match="unverified GitLab policy"):
        git.verify("order-api", "wang")
    configure(monkeypatch, MN01_ADMIN_CHECK="statistics-403")
    with pytest.raises(ValueError):
        gitlab.LiveGitLab()
    git.admin_check = "statistics-403"
    wire.rules["allow_force_push"] = False
    calls = []
    headers = {"x-request-id": "abc", "x-gitlab-meta": '{"correlation_id":"abc"}'}
    forbidden = {"message": "403 Forbidden"}
    reply = [403, forbidden, headers]

    def statistics(request):
        calls.append(request.method)
        assert request.url.path == "/api/v4/application/statistics"
        assert request.headers["PRIVATE-TOKEN"] == wire.secret
        return httpx.Response(reply[0], json=reply[1], headers=reply[2])

    def denied():
        with pytest.raises(HTTPException) as err:
            git.credentials("order-api", "wang")
        assert err.value.status_code == 422
        assert err.value.detail["code"] == "REAL_DELIVERY_NOT_ENABLED"
        assert wire.secret not in str(err.value)
        assert not wire.items and set(calls) <= {"GET"}

    with httpx.Client(transport=httpx.MockTransport(statistics)) as git.http:
        assert git.credentials("order-api", "wang")
        for status in (200, 302, 401, 404, 429, 503):
            reply[0] = status
            denied()
        reply[0] = 403
        for reply[1], reply[2] in (
            ({"message": "denied by proxy"}, headers),
            (forbidden, {}),
            (forbidden, dict(headers, **{"x-request-id": "unrelated"})),
        ):
            denied()
        reply[:] = [403, forbidden, headers]
        assert git.credentials("order-api", "wang")
        count = len(calls)
        for account in (principal, observed):
            for value in (None, True, 0, "false"):
                account["is_admin"] = value
                denied()
            del account["is_admin"]
        for target, field, value in (
            (observed, "id", 7),
            (wire.rules, "allow_force_push", True),
            (wire.routes["projects/1/members/all/3"], "access_level", 20),
            (wire.routes["projects/1/members/all/2"], "access_level", 40),
            (wire.routes["projects/1/access_tokens/9"], "user_id", 3),
        ):
            old = target[field]
            target[field] = value
            denied()
            target[field] = old
        assert len(calls) == count


def test_project_observer_pair(wire, monkeypatch):
    client = gitlab.LiveGitLab()
    client.projects["shop-web"] = {}
    prefix = "ORCHESTRAIL_GITLAB_OBSERVER"
    first, second = secrets.token_hex(), secrets.token_hex()
    monkeypatch.setenv(prefix + "_ORDER_API", first)
    with pytest.raises(ValueError):
        client.observer("order-api")
    monkeypatch.delenv(prefix)
    with pytest.raises(KeyError):
        client.observer("order-api")
    monkeypatch.setenv(prefix + "_SHOP_WEB", first)
    with pytest.raises(ValueError):
        client.observer("shop-web")
    monkeypatch.setenv(prefix + "_SHOP_WEB", second)
    assert client.observer("order-api") == first
    assert client.observer("shop-web") == second
    client.http.close()
