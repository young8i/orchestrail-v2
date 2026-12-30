"""Private loopback Git smart HTTP, real temporary bare repos, synthetic REST facts."""

import base64
import json
import os
import secrets
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from orchestrail_v2.api import engine
from orchestrail_v2.diagnostics import PrivateDict, run_child
from orchestrail_v2.workspace import registry
from test_generic_repo_workspace import SCRIPTS, seed, step
from test_mn01_policy import facts

PROJECT = "hospital-case-management"
REPO = "hospital_case_management"
OWNER = "fixture-person"
HUMAN = 7
TARGETS = {REPO: "stable/v3", "web": "release/" + "candidate-" * 7 + "rc-2", "schema": "snapshot"}
ISSUER = "https://issuer.invalid"


def private(path, value):
    with path.open("x") as file:
        path.chmod(0o600)
        file.write(value)


class Server:
    def __init__(self, root):
        self.root = root
        self.targets = TARGETS.copy()
        self.ca = None
        self.private = root / "private/infra/projects"
        self.folder = self.private / PROJECT
        self.keys = []
        self.paths = {}
        self.credentials = PrivateDict()
        self.mrs = {}
        self.routes = {}
        self.calls = []
        self.writes = []
        self.initial = {}
        self.authenticated = set()
        self.cookies = False
        self.redirect = None
        self.lose_reply = False
        self.revoke_after_push = False

    def setup(self, count=1, *, enabled=True, managed=False):
        self.keys = list(self.targets)[:count]
        for path in (self.root / "private", self.private.parent, self.private, self.folder):
            path.mkdir(mode=0o700)
        repos = []
        for index, key in enumerate(self.keys, 1):
            branch = self.targets[key]
            path = "crb/" + key
            bare = self.root / "remotes" / (path + ".git")
            source = bare.with_suffix(".source")
            source.mkdir(parents=True)
            seed(source, "init", "-b", branch)
            for name, content in {
                **SCRIPTS,
                "a.txt": "original",
                "before.txt": "old file",
                "keep.txt": "unchanged",
            }.items():
                (source / name).write_text(content)
            seed(source, "add", ".")
            seed(source, "commit", "-m", "synthetic baseline")
            (source / ".git").rename(bare)
            seed(bare, "config", "core.bare", "true")
            self.initial[key] = seed(bare, "rev-parse", "HEAD")
            self.paths[key] = bare
            pairs = self.credentials[key] = PrivateDict()
            for role in ("delivery", "observer"):
                pairs[role] = secrets.token_urlsafe()
                private(self.folder / (role + "." + key), pairs[role])
            bot, token_id = 10 + index, 50 + index
            repo = dict(
                repo_key=key,
                node_selector=engine.NODE,
                project_path=path,
                gitlab_project_id=index,
                target_branch=branch,
                bot_user_id=bot,
                observer_bot_id=30 + index,
                observer_token_id=20 + index,
                delivery_token_id=token_id,
                repo_role="INTEGRATION_ONLY" if key == "schema" else "MODIFIABLE",
            )
            repos.append(repo)
            routes = self.routes[key] = facts(dict(id=index, path=path, bot=bot, token_id=token_id))
            routes[True, "user"] = dict(id=30 + index, bot=True, is_admin=False, state="active")
            prefix = f"projects/{index}"
            routes[True, f"{prefix}/members/all/{30 + index}"] = dict(
                id=30 + index, state="active", access_level=40
            )
            routes[True, prefix + "/protected_branches?per_page=100"][0]["name"] = branch
            target = prefix + "/repository/branches/"
            routes[False, target + branch] = dict(routes.pop((False, target + "main")), name=branch)
            for (_, route), data in routes.items():
                if "access_tokens" in route:
                    data["expires_at"] = "2099-01-01"
            self.mrs[key] = []
        scope = [k for k in self.keys if k != "schema"]
        steps = [step(key, slot) for key in scope for slot in ("build", "unit_test")]
        if managed:
            steps.extend(
                [
                    step(REPO, "preview_start", "serve.py"),
                    step(REPO, "preview_healthcheck", "health.py"),
                ]
            )
        config = PrivateDict(
            project_id=PROJECT,
            org_id="org-1",
            name="Synthetic project",
            policy_version="v1",
            repos=repos,
            origin=self.origin,
            users={OWNER: HUMAN},
            transport_policy=registry.HTTP,
            admission=dict(
                preview=managed,
                preview_mode=registry.MANAGED if managed else registry.HEADLESS,
                command_profile=dict(
                    profile_version="v1", steps=steps, cases={"A1": {"expected": "Verified"}}
                ),
                **{right: {OWNER: scope} for right in ("write", "accept", "deliver")},
            ),
        )
        if self.ca:
            del config["transport_policy"]
            private(self.folder / "ca.pem", self.ca)
        if enabled is not None:
            config["real_delivery_allowed"] = enabled
        private(self.folder / "project.json", json.dumps(config))
        return PrivateDict(config, credentials=self.credentials)

    def head(self, key, branch):
        return seed(
            self.paths[key], "for-each-ref", "--format=%(objectname)", "refs/heads/" + branch
        )

    def route(self, handler):
        parsed = urlsplit(handler.path)
        uri = unquote(parsed.path)
        method = handler.command
        body = handler.rfile.read(int(handler.headers.get("content-length", 0)))
        self.cookies |= bool(handler.headers.get("cookie"))
        is_api = uri.startswith("/api/v4/")
        self.calls.append((method, "REST" if is_api else "Git"))
        if self.redirect:
            return handler.respond(self.redirect, headers={"Location": self.origin + "/blocked"})
        if not is_api:
            key = next((k for k in self.keys if uri.startswith("/crb/" + k + ".git/")), None)
            if not key:
                return handler.respond(404)
            expected = "oauth2:" + self.credentials[key]["delivery"]
            if (
                handler.headers.get("Authorization")
                != "Basic " + base64.b64encode(expected.encode()).decode()
            ):
                return handler.respond(401, headers={"WWW-Authenticate": 'Basic realm="fixture"'})
            self.authenticated.add(key)
            if uri.endswith("/git-receive-pack"):
                self.writes.append((key, "PUSH"))
                if self.revoke_after_push:
                    self.routes[key][True, "user"]["is_admin"] = True
            proc = run_child(
                ["git", "http-backend"],
                shell=False,
                timeout=8,
                capture_output=True,
                input=body,
                env=PrivateDict(
                    PATH=os.environ["PATH"],
                    GIT_PROJECT_ROOT=str(self.root / "remotes"),
                    GIT_CONFIG_NOSYSTEM="1",
                    GIT_CONFIG_GLOBAL=os.devnull,
                    GIT_HTTP_EXPORT_ALL="1",
                    PATH_INFO=uri,
                    QUERY_STRING=parsed.query,
                    REQUEST_METHOD=method,
                    CONTENT_TYPE=handler.headers.get("content-type", ""),
                    CONTENT_LENGTH=str(len(body)),
                    REMOTE_USER="fixture",
                    REMOTE_ADDR="127.0.0.1",
                ),
            )
            raw, _, result = proc.stdout.partition(b"\r\n\r\n")
            headers = dict(
                line.split(": ", 1) for line in raw.decode().splitlines() if ": " in line
            )
            return handler.respond(int(headers.pop("Status", "200").split()[0]), result, headers)
        key = next(
            (
                k
                for k in self.keys
                if handler.headers.get("private-token") in self.credentials[k].values()
            ),
            None,
        )
        if not key:
            return handler.respond(403)
        observer = handler.headers["private-token"] == self.credentials[key]["observer"]
        path = uri.removeprefix("/api/v4/")
        project_id = self.keys.index(key) + 1
        if path.startswith("projects/crb/" + key + "/"):
            path = path.replace("projects/crb/" + key + "/", f"projects/{project_id}/", 1)
        if parsed.query == "per_page=100":
            path += "?" + parsed.query
        if method == "GET" and (observer, path) in self.routes[key]:
            data = self.routes[key][observer, path]
            if "/repository/branches/" in path:
                data = dict(data, commit=dict(id=self.head(key, self.targets[key])))
            return handler.json(data)
        if observer or not path.startswith(f"projects/{project_id}/"):
            return handler.respond(403)
        if "/repository/branches/" in path:
            branch = path.split("/repository/branches/")[1]
            head = self.head(key, branch)
            if head:
                return handler.json(dict(name=branch, commit=dict(id=head)))
            return handler.respond(404)
        if "/merge_requests" not in path:
            return handler.respond(404)
        items = self.mrs[key]
        for item in items:
            item["sha"] = self.head(key, item["source_branch"])
        if method == "GET":
            if "/merge_requests/" in path:
                return handler.json(items[int(path.split("/")[-1]) - 1])
            query = parse_qs(parsed.query)
            return handler.json([m for m in items if all(m[k] in v for k, v in query.items())])
        if method not in ("POST", "PUT"):
            return handler.respond(403)
        self.writes.append((key, method))
        data = json.loads(body)
        if method == "POST":
            item = dict(
                data,
                iid=len(items) + 1,
                state="opened",
                source_project_id=project_id,
                target_project_id=project_id,
                sha=self.head(key, data["source_branch"]),
            )
            items.append(item)
        else:
            item = items[int(path.split("/")[-1]) - 1]
            item.update(data)
        if self.lose_reply:
            self.lose_reply = False
            return handler.respond(503)
        return handler.json(item)


@pytest.fixture
def server(tmp_path, monkeypatch, request):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "deploy/mn01/access"))
    for key in list(os.environ):
        if key.startswith("ORCHESTRAIL_") or key.lower().endswith("_proxy"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("ORCHESTRAIL_LAB", str(tmp_path / "lab"))
    monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
    monkeypatch.setenv("ORCHESTRAIL_OIDC_STATE_SECRET", secrets.token_urlsafe(40))
    monkeypatch.setenv("ORCHESTRAIL_OIDC_ISSUER", ISSUER)
    with listening(tmp_path, secure=getattr(request, "param", None) == "https") as fixture:
        yield fixture


@contextmanager
def listening(tmp_path, *, secure=False):
    fixture = Server(tmp_path)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, status, body=b"", headers=None):
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def json(self, value):
            self.respond(
                200,
                json.dumps(value).encode(),
                {
                    "Content-Type": "application/json",
                    "Set-Cookie": "discard=yes; Path=/",
                },
            )

        def handle_request(self):
            fixture.route(self)

        do_GET = do_POST = do_PUT = handle_request

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        scheme = "http"
        if secure:
            scheme = "https"
            fixture.ca = tls(http, tmp_path)
        fixture.origin = f"{scheme}://127.0.0.1:{http.server_port}"
        thread = threading.Thread(target=http.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield fixture
        finally:
            http.shutdown()
            thread.join()


def tls(http, root):
    """Use a temporary, isolated CA and an IP SAN for this one loopback socket."""
    import ipaddress
    import ssl
    from datetime import UTC, datetime, timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    now = datetime.now(UTC)
    pem = serialization.Encoding.PEM

    def certificate(name, issuer, key):
        return (
            x509.CertificateBuilder()
            .serial_number(x509.random_serial_number())
            .subject_name(name)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
        )

    ca_name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, "Fixture Root")])
    name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, "127.0.0.1")])
    ca_key = rsa.generate_private_key(65537, 2048)
    key = rsa.generate_private_key(65537, 2048)
    ca = (
        certificate(ca_name, ca_name, ca_key)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        certificate(name, ca_name, key)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False
        )
        .sign(ca_key, hashes.SHA256())
    )
    chain = root / "local.pem"
    private(
        chain,
        (
            leaf.public_bytes(pem)
            + key.private_bytes(
                pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        ).decode(),
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(chain)
    chain.unlink()
    http.socket = context.wrap_socket(http.socket, server_side=True)
    return ca.public_bytes(pem).decode()
