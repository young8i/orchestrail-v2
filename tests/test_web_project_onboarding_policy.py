"""Policy, protocol and application boundary checks with isolated synthetic inputs."""

import json
import secrets
import socket
import ssl
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrail_v2.api.app import create_app
from orchestrail_v2.delivery import builtin_gitlab as transport
from orchestrail_v2.infra import gitlab
from orchestrail_v2.node import auth
from orchestrail_v2.runner.profile import TOOLS
from orchestrail_v2.workspace import registry
from test_execution_node_contract import REG, NODE
from test_web_project_onboarding import (
    BASE, PATH, ORIGIN, get, inspection, installation, project, send, web as site,
)

web = site
DRAFT = BASE + "/_draft/remote-inspect"
POLICY = "INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED"
ALLOW = "ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST"


@pytest.fixture(scope="module")
def guards(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        with installation(tmp_path_factory.mktemp("boundaries"), patch) as w:
            yield w


@pytest.mark.parametrize("host", [
    "10.0.0.0:1", "10.255.255.255:65535", "172.16.0.1:8888", "172.31.255.255:8443",
    "192.168.0.1:80", "192.168.255.255:999",
])
def test_o2_default_http(web, host):
    data = project()
    data["origin"] = "http://" + host
    assert get(web)["allowed_intranet_http_origins"] == []
    result = send(web, BASE, data, 201)
    assert result["remote_origin_redacted"] == data["origin"]
    with web.pilot.lease(data["project_id"]) as adapter:
        assert not adapter.http.follow_redirects and not adapter.http.trust_env
        assert adapter.service._origin == data["origin"]
        assert not adapter.write_enabled


@pytest.mark.parametrize("host", [
    "8.8.8.8:443", "169.254.169.254:80", "127.0.0.1:1201", "127.255.0.1:80", "[::1]:8000",
    "[::ffff:10.1.1.1]:8888", "[fd00::1]:9001", "224.1.1.1:88", "0.0.0.0:90",
    "172.15.255.255:9000", "172.32.0.0:9000", "192.169.1.1:1", "100.64.1.1:93",
    "git.internal:8080", "localhost:8080", "10.12.1.1", "10.12.1.1:65536", "10.12.1.1:0",
    "10.12.1.1:-1", "10.12.1.1:024", "10.1.1.1:80/", "10.12.1.1:80?ref=x",
    "10.12.1.1:80#x", "10.12.1.1:8080/path", "010.0.0.1:8080", "10.1:8080",
    "10.1.0x1.0:80", "10.12.1.1.:8000", "10.12.1.1:88@localhost:80",
])
def test_http_rejection(guards, host):
    result = send(guards, BASE, dict(project(), origin="http://" + host), 422, POLICY)
    assert result["error"]["retryable"] is False
    assert not list(guards.root.iterdir()) and not guards.upstream.calls


@pytest.mark.parametrize("change", [
    {"confirm_intranet_http_risk": False}, {"confirm_intranet_http_risk": 1},
    {"confirm_intranet_http_risk": "true"}, {"confirm_intranet_http_risk": None},
    {"ca_bundle_pem": ""}, {"ca_bundle_pem": "invalid"}, {"transport_policy": registry.HTTPS},
])
def test_explicit_confirmation_and_no_ca(guards, change):
    send(guards, BASE, dict(project(), **change), 422, POLICY)


def test_o2_optional_tightening(web, monkeypatch):
    unconfirmed = project()
    del unconfirmed["confirm_intranet_http_risk"]
    send(web, BASE, unconfirmed, 422, POLICY)
    other = "http://172.18.6.1:8080"
    monkeypatch.setenv(ALLOW, other)
    assert get(web)["allowed_intranet_http_origins"] == [other]
    send(web, BASE, project(), 422, POLICY)
    send(web, DRAFT, inspection(project()), 422, POLICY)
    monkeypatch.setenv(ALLOW, f"{other}, {ORIGIN}")
    assert get(web)["allowed_intranet_http_origins"] == [other, ORIGIN]
    send(web, BASE, project(), 201)
    monkeypatch.setenv(ALLOW, other)
    send(web, PATH+"/verify", {}, 422, POLICY)
    send(web, PATH+"/remote-inspect", inspection(project(), False), 422, POLICY)
    assert not web.upstream.calls


@pytest.mark.parametrize("proxy", ["http_proxy", "HTTPS_PROXY", "All_Proxy", "NO_PROXY"])
def test_proxy_denied(guards, monkeypatch, proxy):
    monkeypatch.setenv(proxy, "synthetic")
    send(guards, BASE, project(), 422, POLICY)
    assert not guards.upstream.calls


@pytest.mark.parametrize("host", [
    "127.0.0.1", "169.254.169.254", "0.0.0.0", "224.1.1.1", "localhost", "app.localhost",
    "[::]", "[::1]", "[fe80::100]", "[ff02::1]", "[::ffff:172.16.0.1]", "[::ffff:7f00:1]",
    "0x7f000001", "127.1", "2130706433", "192.168.2.1:33/a", "example.com@127.0.0.1",
])
def test_https_literal_policy(guards, host):
    data = dict(project(), origin="https://" + host, transport_policy=registry.HTTPS)
    send(guards, BASE, data, 422, POLICY)
    assert not guards.upstream.calls


@pytest.mark.parametrize("host", ["10.0.1.2", "172.25.0.1:8443", "192.168.0.1", "8.8.8.8"])
def test_https_strict(web, host):
    data = dict(project(), origin="https://" + host, transport_policy=registry.HTTPS)
    send(web, BASE, data, 201)
    with web.pilot.lease(data["project_id"]) as adapter:
        context = adapter.http._transport._pool._ssl_context
        assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
        assert not adapter.http.trust_env and not adapter.http.follow_redirects


@pytest.mark.parametrize("pem", ["x" * 32769, "-----BEGIN PRIVATE KEY-----", "invalid"])
def test_ca_must_be_public_and_bounded(guards, pem):
    data = dict(project(), origin="https://10.22.1.1", transport_policy=registry.HTTPS, ca_bundle_pem=pem)
    send(guards, BASE, data, 422, POLICY)


def test_https_connect_is_pinned_and_mixed_rebinding_denied(web, monkeypatch):
    data = dict(project(), origin="https://git.example.invalid:999", transport_policy=registry.HTTPS)
    web.upstream.add(data)
    seen = []
    destinations = ["10.2.3.4"]

    def resolve(host, port, **kwargs):
        assert host == "git.example.invalid" and port == 999
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, port)) for ip in destinations]

    def request(self, req):
        seen.append((req.url.host, req.headers["Host"], req.extensions.get("sni_hostname")))
        return web.upstream.handle(req)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", request)
    send(web, BASE, data, 201)
    send(web, PATH+"/remote-inspect", inspection(data, False))
    assert seen and set(seen) == {("10.2.3.4", "git.example.invalid:999", "git.example.invalid")}
    count = len(seen)
    for ip in ("127.0.0.2", "169.254.1.2", "224.1.2.3", "::ffff:10.0.0.1"):
        destinations[:] = ["10.2.3.4", ip]
        send(web, DRAFT, inspection(data), 422, POLICY)
    destinations[:] = ["127.0.0.2"]
    send(web, PATH+"/verify", {}, 422, POLICY)
    assert len(seen) == count


@pytest.mark.parametrize("path", [
    "../pom.xml", "..", "/abs", "C:/manifest", "a//manifest", "a/../manifest", ".git/config",
    "%2e%2e/root", "foo\\bar", "COM1/index", "ambiguous.", "bad?query", "bad:ref", "nul",
])
def test_inspect_relative_only(guards, path):
    send(guards, DRAFT, dict(inspection(project()), file_paths=[path]), 422)
    assert not guards.upstream.calls


@pytest.mark.parametrize("suffix", [
    "%2E%2E%2Fabs/raw?ref=main", "nested/file/raw?ref=main", "file/raw?ref=main&x=y",
    "file/raw?ref=other", "x%252Fy/raw?ref=main", "file/delete?ref=main",
])
def test_get_files_cannot_expand_scope(web, suffix):
    send(web, BASE, project(), 201)
    with web.pilot.lease("clinic-tools") as adapter:
        for observer in (False, True):
            with pytest.raises(transport.TransportViolation):
                adapter.get("lib-1", "projects/1/repository/files/" + suffix, observer)
    assert not web.upstream.calls


class Chunks(httpx.SyncByteStream):
    def __init__(self, total):
        self.total = total
        self.closed = False
        self.read = 0

    def __iter__(self):
        for _ in range(self.total):
            self.read += 1
            yield b"x" * 65536

    def close(self):
        self.closed = True


@pytest.mark.parametrize("kind", ["verify", "inspect", "draft"])
def test_response_overflow_aborts_early(web, kind):
    data = project()
    web.upstream.add(data)
    send(web, BASE, data, 201)
    stream = Chunks(256)
    web.upstream.failure = lambda req: httpx.Response(200, stream=stream)
    if kind == "verify":
        report = send(web, PATH+"/verify", {})
        assert report["overall_status"] == "FAIL" and not report["can_enable_simulation"]
    else:
        draft = kind == "draft"
        send(web, DRAFT if draft else PATH+"/remote-inspect", inspection(data, draft), 422)
    assert stream.closed and stream.read == 17


def test_file_digest_stream_boundary(web):
    data = project()
    web.upstream.add(data)
    handler = web.upstream.handle
    for chunks in (16, 17):
        stream = Chunks(chunks)
        web.upstream.handle = lambda req: (
            httpx.Response(200, stream=stream) if "/repository/files/" in req.url.path else handler(req)
        )
        result = send(web, DRAFT, inspection(data), 200 if chunks == 16 else 422)
        if chunks == 16:
            assert result["reviewed_files"][0]["size_bytes"] == 2**20
        assert stream.read == chunks and stream.closed


@pytest.mark.parametrize("fault", [
    "real", "no-repos", "many", "demo", "all-integration", "tool", "no-hash", "shell", "uppercase",
    "no-build", "preview", "wrong-actor", "other-org", "no-person", "alias", "rights", "duplicates",
])
def test_reject_invalid_configs_before_disk(guards, fault):
    data = project()
    step = data["command_profile"]["steps"][0]
    member = data["member_bindings"][0]
    assert len(TOOLS) == 16
    if fault == "real":
        data["real_delivery_allowed"] = True
    elif fault == "no-repos":
        data["repos"] = []
    elif fault == "many":
        data = project(17)
    elif fault == "demo":
        data["repos"][0]["repo_key"] = "order-api"
    elif fault == "all-integration":
        data["repos"][0]["repo_role"] = "INTEGRATION_ONLY"
    elif fault == "tool":
        step["argv"] = ["other-program"]
    elif fault == "no-hash":
        step["reviewed_files"] = {}
    elif fault == "shell":
        step["argv"].append("x;y")
    elif fault == "uppercase":
        step["reviewed_files"]["pom.xml"] = "A"*64
    elif fault == "no-build":
        step["slot"] = "lint"
    elif fault == "preview":
        data["preview_mode"] = registry.MANAGED
    elif fault == "wrong-actor":
        member["actor_id"] = "wang"
    elif fault == "other-org":
        member["actor_id"] = "staff-other"
    elif fault == "no-person":
        member["gitlab_user_id"] = None
    elif fault == "alias":
        data["project_id"] = "demo-shadow"
    elif fault == "rights":
        member["rights"]["write_repos"] = ["outside"]
    elif fault == "duplicates":
        data["member_bindings"].append(dict(member, project_role="INDEPENDENT_SECURITY"))
    send(guards, BASE, data, 422)
    assert not list(guards.root.iterdir()) and not guards.upstream.calls


def test_production_csrf_body_and_node_boundary(tmp_path, monkeypatch):
    origin = "https://app.example.invalid"
    monkeypatch.setenv("ORCHESTRAIL_PUBLIC_ORIGIN", origin)
    monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
    trust = tmp_path / "nodes"
    trust.write_text(json.dumps({NODE: dict(key=secrets.token_hex(32), org_id="org-1",
                                          endpoint=REG["preview_proxy_endpoint"])}))
    trust.chmod(0o600)
    monkeypatch.setenv("ORCHESTRAIL_NODE_TRUST_FILE", str(trust))
    app = create_app("sqlite://", env="production")

    @app.post("/v2/internal/nodes/not-a-machine")
    def browser_only():
        return {}

    headers = {"Origin": origin, "Sec-Fetch-Site": "same-origin"}
    with TestClient(app, base_url=origin) as client:
        for fields in ({}, {"Origin": origin}, {"Sec-Fetch-Site": "same-origin"},
                       {**headers, "Origin": "https://bad.invalid"},
                       {**headers, "Sec-Fetch-Site": "cross-site"},
                       {**headers, "Sec-Fetch-Site": "same-site"},
                       {**headers, "X-Actor-Id": "admin"}):
            for path in (BASE, "/v2/tasks", "/v2/auth/logout", "/v2/internal/nodes/not-a-machine"):
                result = client.post(path, headers=fields, json={})
                assert result.status_code == 403
                assert result.headers["Referrer-Policy"] == "no-referrer"
                assert result.headers["Cache-Control"] == "no-store"
                assert result.headers["X-Content-Type-Options"] == "nosniff"
        for site in ("none", "same-origin"):
            assert client.post("/v2/auth/logout", headers={**headers, "Sec-Fetch-Site": site}).status_code == 401
        assert client.post("/v2/auth/login").status_code == 404
        assert client.post(BASE, headers=headers, content=iter([b"x"*131072, b"y"])).status_code == 413
        assert client.post(BASE, headers=headers, content=b"x"*131072).status_code == 401
        path = "/v2/internal/nodes/register"
        data = json.dumps(dict(REG, capabilities=["docker", "browser:playwright_chromium"],
                               browser_runners=["playwright_chromium"])).encode()
        for bad in ({"Origin": origin}, {"Cookie": "x=y"}, {"Sec-Fetch-Site": "none"}):
            assert client.post(path, headers=auth.signed(NODE, path, data) | bad, content=data).status_code == 403
        assert client.post(path, content=data, headers={"Content-Type": "application/json"}).status_code == 403
        signed = auth.signed(NODE, path, data)
        assert client.post(path, headers=signed, content=data).is_success
        assert client.post(path, headers=signed, content=data).status_code == 403
        assert client.patch(path, headers={"Idempotency-Key": uuid4().hex}).status_code == 405


def test_deadline_and_binding(web):
    send(web, BASE, project(), 201)
    with web.pilot.lease("clinic-tools") as adapter:
        assert isinstance(adapter, gitlab.GenericGitLabAdapter)
        bound = adapter.service._origin
        adapter.service._origin = bound + "0"
        with pytest.raises(transport.TransportViolation):
            adapter.get("lib-1", "user")
        adapter.service._origin = bound
        marker = transport.deadline.set(0)
        try:
            with pytest.raises(httpx.ReadTimeout):
                adapter.get("lib-1", "user")
        finally:
            transport.deadline.reset(marker)
    assert not web.upstream.calls
