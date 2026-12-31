"""Use fresh synthetic material, the normal loader, and a single loopback REST server."""

from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import threading
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
from fastapi import HTTPException

from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.infra.gitlab import GenericGitLabAdapter
from orchestrail_v2.infra.gitlab_transition import load_projects
from orchestrail_v2.workspace import registry
from test_mn01_policy import facts

ACCESS = Path(__file__).resolve().parents[1] / "deploy/mn01/access"
PROJECT, KEY, PATH = "synthetic-one", "component", "fixture/single"
PERSON, BRANCH = "fixture-person", "release/green"
HTTP = registry.HTTP


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.syspath_prepend(str(ACCESS))
    for key in list(os.environ):
        if key not in {"PATH", "HOME", "TMPDIR", "LC_CTYPE", "LANG"}:
            monkeypatch.delenv(key)


def material():
    return PrivateDict(
        delivery=secrets.token_urlsafe(), observer=secrets.token_urlsafe()
    )


def approval(origin, network=False, path=PATH, branch=BRANCH, person=PERSON):
    if origin.startswith("http:"):
        return [
            HTTP,
            origin + "/" + path,
            "1",
            branch,
            person,
            "7",
            "HTTP-GET" if network else "HTTP-LOCAL",
        ]
    return ["", origin + "/" + path, "1", branch, person, "7", "HTTPS"]


def entry(origin, *, person=PERSON, key=KEY, branch=BRANCH, path=PATH, tool="python3"):
    http = origin.startswith("http:")
    fields = [
        "org-1",
        "Fixture",
        "p1",
        HTTP if http else "",
        origin,
        key,
        path,
        "1",
        branch,
        "runner",
        "",
        person,
        "7",
        "11",
        "51",
        "31",
        "21",
        "r1",
        "",
    ]
    for slot in ("install", "build", "lint", "unit_test"):
        if slot in ("install", "lint"):
            fields.append("")
        else:
            fields.extend(
                [tool, "-I", slot + ".py", "", "", "", slot + ".py", "a" * 64, ""]
            )
    fields.extend(["YES", "NO", "YES", "NO", "NO", "NO"])
    if not http:
        fields.append("")
    return [*fields, *approval(origin, path=path, branch=branch, person=person)]


def credentials(pair):
    return [value for value in pair.values() for _ in range(2)]


def operate(root, cmd, values, project=PROJECT):
    import m1_project

    answers = iter(values)
    return m1_project.operate(root, cmd, project, lambda _: next(answers))


def stage(root, origin, pair, project=PROJECT, **kw):
    values = [*entry(origin, **kw), *credentials(pair), "INSTALL"]
    return operate(root, "stage", values, project)


@pytest.fixture
def enrolled(tmp_path):
    root = tmp_path.resolve()
    root.chmod(0o700)
    origin = "https://fixture.invalid"
    pair = material()
    assert stage(root, origin, pair)
    folder = root / "private/infra/projects"
    return root, origin, folder, pair


def test_enroll_compare_rekey_withdraw(enrolled, monkeypatch):
    import m1_files

    root, origin, folder, pair = enrolled
    target = folder / PROJECT
    for path in (root / "private", folder.parent, folder, target):
        assert path.stat().st_mode & 0o777 == 0o700
    assert {path.name for path in target.iterdir()} == {
        "project.json",
        "observer." + KEY,
        "delivery." + KEY,
    }
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in target.iterdir())
    data = load_projects(folder)[PROJECT]
    assert data["credentials"][KEY] == pair
    assert data["admission"]["preview_mode"] == registry.HEADLESS
    assert all(
        value not in (target / "project.json").read_text() for value in pair.values()
    )
    adapter = GenericGitLabAdapter(data)
    with adapter.http:
        assert not adapter.write_enabled and adapter.policy == registry.HTTPS
    assert operate(
        root, "compare", [*approval(origin), *entry(origin), *credentials(pair)]
    )
    assert not operate(
        root, "compare", [*approval(origin), *entry(origin), *credentials(material())]
    )
    replacement = material()
    answers = [
        *approval(origin),
        "111",
        "151",
        "131",
        "121",
        *credentials(replacement),
        "INSTALL",
    ]
    with monkeypatch.context() as patch:
        real = m1_files.sync

        def fail_after_exchange(path):
            if path == folder:
                raise OSError
            real(path)

        patch.setattr(m1_files, "sync", fail_after_exchange)
        with pytest.raises(OSError):
            operate(root, "rotate", answers)
    assert load_projects(folder)[PROJECT] == data
    assert list(folder.parent.iterdir()) == [folder]
    with pytest.raises(ValueError):
        operate(root, "rotate", [*answers[:11], *credentials(pair), "INSTALL"])
    assert operate(root, "rotate", answers)
    assert load_projects(folder)[PROJECT]["credentials"][KEY] == replacement
    assert operate(root, "revoke", [*approval(origin), "REMOVE"])
    assert not list(folder.iterdir())


@pytest.mark.parametrize(
    "bad",
    [
        "hard",
        "sym",
        "ancestor",
        "file",
        "directory",
        "extra",
        "legacy",
        "duplicate",
        "policy",
        "real",
        "person",
        "multirepo",
        "multiuser",
        "missing",
        "unknown",
        "repeat",
        "timeout",
        "digest",
        "grant",
        "preview",
        "id",
    ],
)
def test_tampering_fails_before_step(enrolled, bad):
    root, origin, folder, _ = enrolled
    target = folder / PROJECT
    path = target / "project.json"
    dest = target / ("delivery." + KEY)
    data = json.loads(path.read_text())
    steps = data["admission"]["command_profile"]["steps"]
    if bad == "hard":
        os.link(dest, root / "other")
    elif bad == "sym":
        dest.rename(root / "other")
        dest.symlink_to(root / "other")
    elif bad == "ancestor":
        folder.rename(root / "other")
        folder.symlink_to(root / "other", target_is_directory=True)
    elif bad == "file":
        dest.chmod(0o644)
    elif bad == "directory":
        target.chmod(0o755)
    elif bad in ("extra", "legacy"):
        (target / ("binding.json" if bad == "legacy" else "extra")).touch(mode=0o600)
    elif bad == "duplicate":
        path.write_text(path.read_text().replace('"users":', '"users": {}, "users":'))
    else:
        if bad == "policy":
            data["transport_policy"] = HTTP
        elif bad == "real":
            data["real_delivery_allowed"] = True
        elif bad == "person":
            data["users"] = {"Developer196": 7}
        elif bad == "multiuser":
            data["users"]["other"] = 8
        elif bad == "multirepo":
            data["repos"].append(dict(data["repos"][0], repo_key="other"))
        elif bad == "missing":
            steps.pop()
        elif bad == "unknown":
            steps[0]["argv"] = ["unreviewed-tool"]
        elif bad == "repeat":
            steps.append(steps[0])
        elif bad == "timeout":
            steps[0]["timeout_seconds"] = 301
        elif bad == "digest":
            steps[0]["reviewed_files"]["build.py"] = "invalid"
        elif bad == "grant":
            data["admission"]["write"] = {"other": [KEY]}
        elif bad == "preview":
            data["admission"]["preview_mode"] = registry.MANAGED
        elif bad == "id":
            data["repos"][0]["observer_bot_id"] = 11
        path.write_text(json.dumps(data))
    with pytest.raises((ValueError, HTTPException)) as raised:
        operate(root, "step1", approval(origin, network=True))
    assert not isinstance(raised.value, StopIteration)


@pytest.mark.parametrize(
    "bad", ["source", "credential", "demo", "duplicate", "case", "key", "argv"]
)
def test_stage_is_exclusive_and_project_scoped(enrolled, bad):
    root, origin, folder, pair = enrolled
    other, config = "synthetic-two", {}
    other_origin = "https://another.invalid"
    if bad == "source":
        other_origin = origin
    elif bad == "demo":
        config["person"] = "demo-fixture"
    elif bad == "duplicate":
        other = PROJECT
    elif bad == "case":
        other = PROJECT.upper()
    elif bad == "key":
        config["key"] = "order-api"
    elif bad == "argv":
        config["tool"] = "sh"
    with pytest.raises((ValueError, HTTPException)):
        stage(
            root,
            other_origin,
            pair if bad == "credential" else material(),
            project=other,
            **config,
        )
    assert list(folder.iterdir()) == [folder / PROJECT]
    assert list(folder.parent.iterdir()) == [folder]
    assert load_projects(folder)[PROJECT]["credentials"][KEY] == pair


def test_static_policy_has_no_runtime_override():
    import m1_project

    assert m1_project.ORIGIN == "http://10.67.76.72:8888"
    assert m1_project.PROJECT == "crb/hospital_case_management"
    config = dict(
        origin=m1_project.ORIGIN,
        transport_policy=HTTP,
        users={"fixture": 1},
        repos=[dict(project_path=m1_project.PROJECT)],
    )
    assert m1_project.pin(config)
    for wrong in (
        "http://127.0.0.1:8888",
        "http://10.67.76.72:8889",
        "http://10.67.76.72",
        "http://10.67.76.72:8888/",
        "https://10.67.76.72:8888",
        "http://[::1]:8888",
    ):
        with pytest.raises(ValueError):
            m1_project.pin(dict(config, origin=wrong))
    with pytest.raises(ValueError):
        m1_project.pin(dict(config, repos=[dict(project_path=PATH)]))
    with pytest.raises(ValueError):
        m1_project.pin(dict(config, transport_policy=registry.HTTPS))


@contextmanager
def listening(secure_root=None):
    pair = material()
    routes = facts(dict(id=1, bot=11, token_id=51, path=PATH))
    routes[True, "user"] = dict(id=31, bot=True, is_admin=False, state="active")
    routes[True, "users/7"].update(username=PERSON, is_admin=False)
    routes[True, "projects/1/members/all/31"] = dict(
        id=31, state="active", access_level=40
    )
    rules = routes[True, "projects/1/protected_branches?per_page=100"]
    rules[0]["name"] = BRANCH
    branch = routes.pop((False, "projects/1/repository/branches/main"))
    branch["name"] = BRANCH
    routes[False, "projects/1/repository/branches/" + BRANCH] = branch
    for (_, path), obj in routes.items():
        if "access_tokens" in path:
            obj["expires_at"] = "2099-01-01"
    stats = Counter()
    state = SimpleNamespace(
        routes=routes,
        pair=pair,
        branch=branch,
        rules=rules,
        stats=stats,
        redirect=False,
        pages=False,
        raw=None,
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_request(self):
            path = unquote(self.path.removeprefix("/api/v4/"))
            value = self.headers.get("private-token")
            observer = value == pair["observer"]
            stats[self.command] += 1
            stats["cookie"] += int("Cookie" in self.headers)
            stats["other"] += int(
                not self.path.startswith("/api/v4/")
                or (observer, path) not in routes
                or value not in pair.values()
            )
            stats["observer" if observer else "delivery"] += 1
            status = 302 if state.redirect else 403 if stats["other"] else 200
            self.send_response(status)
            if state.redirect:
                self.send_header("Location", "/forbidden")
            if state.pages:
                self.send_header("X-Total-Pages", "2")
            self.send_header("Set-Cookie", "transient=x; Path=/")
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                state.raw or json.dumps(routes.get((observer, path), {})).encode()
            )

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = handle_request

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        scheme = "http"
        if secure_root:
            from test_generic_gitlab_server import tls

            state.ca = tls(server, secure_root)
            scheme = "https"
        state.origin = scheme + "://127.0.0.1:" + str(server.server_port)
        thread = threading.Thread(
            target=server.serve_forever, args=(0.02,), daemon=True
        )
        thread.start()
        try:
            yield state
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def probe(tmp_path, monkeypatch):
    import m1_project

    root = tmp_path.resolve()
    root.chmod(0o700)
    with listening() as server:
        monkeypatch.setattr(m1_project, "ORIGIN", server.origin)
        monkeypatch.setattr(m1_project, "PROJECT", PATH)
        assert stage(root, server.origin, server.pair)
        server.root = root
        yield server


def test_only_explicit_project_and_no_side_effects(probe, monkeypatch):
    assert stage(
        probe.root,
        "https://other.invalid",
        material(),
        project="other",
        path="fixture/other",
    )
    stats = probe.stats
    connect = socket.socket.connect

    def loopback(sock, address):
        if address != ("127.0.0.1", int(probe.origin.rsplit(":", 1)[1])):
            stats["other"] += 1
            raise AssertionError
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", loopback)
    before = set(probe.root.rglob("*"))

    def profile(frame, event, arg):
        if event != "call":
            return
        file, name = frame.f_code.co_filename, frame.f_code.co_name
        if (
            "subprocess.py" in file
            and name == "__init__"
            or "/api/outbox.py" in file
            or "/ai/probe.py" in file
            or "engineer" in file
            or "/infra/preflight.py" in file
            or "/sqlalchemy/engine/" in file
            or "/sqlalchemy/orm/session.py" in file
            or "/psycopg/" in file
            or "/temporalio/" in file
        ):
            stats["forbidden"] += 1

    previous = sys.getprofile()
    try:
        sys.setprofile(profile)
        assert operate(probe.root, "step1", approval(probe.origin, True))
    finally:
        sys.setprofile(previous)
    assert stats == Counter(GET=13, delivery=4, observer=9)
    assert set(probe.root.rglob("*")) == before


@pytest.mark.parametrize(
    "bad",
    [
        "delivery",
        "observer",
        "member",
        "human",
        "branch",
        "push",
        "rule",
        "extra",
        "admin",
        "expired",
        "wrong-role",
        "redirect",
        "pages",
        "duplicate",
        "denied",
        "wrong-target",
        "wrong-id",
        "proxy",
    ],
)
def test_single_get_rejects_drift(probe, monkeypatch, bad):
    values = approval(probe.origin, True)
    token = "personal_access_tokens/self"
    if bad == "delivery":
        probe.routes[False, token]["scopes"] = ["api"]
    elif bad == "observer":
        probe.routes[True, token]["scopes"] = ["read_api", "api"]
    elif bad == "member":
        probe.routes[True, "projects/1/members/all/7"]["access_level"] = 20
    elif bad == "human":
        probe.routes[True, "users/7"]["bot"] = True
    elif bad == "branch":
        probe.branch["protected"] = False
    elif bad == "push":
        probe.branch["can_push"] = True
    elif bad == "rule":
        probe.rules[0]["name"] = "*"
    elif bad == "extra":
        probe.rules[0]["push_access_levels"].append(dict(access_level=30))
    elif bad == "admin":
        probe.routes[True, "user"]["is_admin"] = True
    elif bad == "expired":
        probe.routes[True, token]["expires_at"] = "2001-01-01"
    elif bad == "wrong-role":
        probe.routes[True, "projects/1/members/all/11"]["access_level"] = 40
    elif bad == "redirect":
        probe.redirect = True
    elif bad == "pages":
        probe.pages = True
    elif bad == "duplicate":
        probe.raw = b'{"id":31,"id":31}'
    elif bad == "denied":
        values[-1] = "HTTP-LOCAL"
    elif bad == "wrong-target":
        values[3] = "main"
    elif bad == "wrong-id":
        values[2] = "2"
    elif bad == "proxy":
        monkeypatch.setenv("ALL_PROXY", probe.origin)
    with pytest.raises((ValueError, HTTPException)) as error:
        operate(probe.root, "step1", values)
    assert not isinstance(error.value, StopIteration)
    assert probe.stats["other"] == probe.stats["cookie"] == 0
    if bad in ("denied", "wrong-target", "wrong-id", "proxy"):
        assert not probe.stats
    if bad in ("redirect", "pages", "duplicate"):
        assert probe.stats["GET"] == 1


def test_default_tls_no_fallback_and_approved_ca(tmp_path):
    root = tmp_path.resolve()
    root.chmod(0o700)
    with listening(root) as server:
        fields = entry(server.origin)
        fields[-8:-8] = server.ca.splitlines()
        assert operate(root, "stage", [*fields, *credentials(server.pair), "INSTALL"])
        assert operate(root, "step1", approval(server.origin, True))
        assert server.stats == Counter(GET=13, delivery=4, observer=9)
        (root / "private/infra/projects" / PROJECT / "ca.pem").unlink()
        with pytest.raises(ValueError):
            operate(root, "step1", approval(server.origin, True))
        assert server.stats == Counter(GET=13, delivery=4, observer=9)


def test_real_command_boundary_and_untrusted_response(
    probe, monkeypatch, caplog, capsys
):
    import m1
    from logging import DEBUG

    monkeypatch.setattr(m1, "console", lambda: probe.root)
    monkeypatch.chdir(probe.root)
    with caplog.at_level(DEBUG):
        for failure in (False, True):
            if failure:
                probe.raw = json.dumps(dict(error=probe.pair, user=PERSON)).encode()
            replies = iter(approval(probe.origin, True))
            monkeypatch.setattr(m1.getpass, "getpass", lambda _: next(replies))
            assert m1.main(["step1", PROJECT]) == int(failure)
            assert capsys.readouterr() == ("ok=false\n" if failure else "ok=true\n", "")
    assert not caplog.text and probe.stats["GET"] == 14


def test_mandatory_hidden_confirmation_and_cleanup(tmp_path, monkeypatch, capsys):
    import m1
    import getpass
    import warnings

    root = tmp_path.resolve()
    root.chmod(0o700)
    monkeypatch.setattr(m1, "console", lambda: root)
    monkeypatch.chdir(root)
    fields = entry("https://fixture.invalid")
    replies = iter(fields + [secrets.token_urlsafe()])

    def hidden(_):
        value = next(replies, None)
        if value is None:
            warnings.warn(secrets.token_urlsafe(), getpass.GetPassWarning)
            pytest.fail("fallback reached")
        return value

    monkeypatch.setattr(m1.getpass, "getpass", hidden)
    assert m1.main(["stage", PROJECT]) == 1
    assert capsys.readouterr() == ("ok=false\n", "")
    assert not list((root / "private").rglob("*.*"))
    pair = material()
    values = iter([*fields, *credentials(pair), "INSTALL"])
    monkeypatch.setattr(m1.getpass, "getpass", lambda _: next(values))
    assert m1.main(["stage", PROJECT]) == 0
    assert capsys.readouterr() == ("ok=true\n", "")
    assert (
        load_projects(root / "private/infra/projects")[PROJECT]["credentials"][KEY]
        == pair
    )
