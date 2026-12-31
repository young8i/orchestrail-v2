"""M-2 onboarding on disposable PG16, private sockets and local Git smart HTTP."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
import logging
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4
import warnings

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    warnings.simplefilter("ignore")

from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.infra.vault import generation
from orchestrail_v2.persistence import models as m
import test_m2_runtime as rt
from test_mn01_delivery import session
from test_mn01_review import home as installation
from test_web_project_onboarding import lifecycle, project

home = installation
ADMIN = "governance-person"
ROLE = "PLATFORM_ADMIN"
ORG = rt.ORG
GRANT = text("SELECT public.grant_onboarded_project_role(:project, :uid, :role)")
REVOKE = text("SELECT public.revoke_onboarded_project_roles(:project)")
BASE = "admin/projects"
ITEM = BASE + "/" + rt.PROJECT
HOST = "10.19.87.21"


@contextmanager
def cluster(home):
    with rt.provision(home) as api, ExitStack() as stack:
        owner = create_engine(home.database("owner"))
        stack.callback(owner.dispose)
        with owner.connect() as conn:
            assert conn.dialect.server_version_info[:2] == (16, 16)
            assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0009"
        yield api, owner


def test_admin_device_and_empty_install(home):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from device import Device
    from m2_registry import IDENTITIES, assigned, principals

    demo = rt.device(home.PRIVATE, "device.pub")
    key = rt.enroll(home, ADMIN, ROLE)
    issuer = Device(home.PRIVATE, rt.ORIGIN)
    challenge = secrets.token_bytes()
    signature = key.sign(challenge, ec.ECDSA(hashes.SHA256()))
    assert issuer.principal(challenge, signature, ()) == ("subject-" + ADMIN, ROLE, ORG)
    for role in ("DEVELOPER", "INDEPENDENT_SECURITY", "OPS"):
        with pytest.raises(ValueError):
            rt.enroll(home, ADMIN, role, subject="distinct")
        with pytest.raises(ValueError):
            rt.enroll(home, "another", role, key=key)
    with pytest.raises(ValueError):
        rt.enroll(home, "another", ROLE, key=demo)
    with pytest.raises(ValueError):
        rt.enroll(home, "another", ROLE, subject="subject-" + ADMIN)
    assert list(principals(home.PRIVATE)) == [ADMIN]
    with cluster(home) as (api, _), api() as db:
        assert assigned(db, IDENTITIES) == {(ADMIN, ROLE)}
        assert db.get(m.ProjectRow, IDENTITIES).readiness_status != "READY"
        assert not db.get(m.ProjectRoleRow, (ADMIN, "mall-core", ROLE))
    (home.PRIVATE / "infra/principals" / (ADMIN + ".json")).unlink()
    with pytest.raises(ValueError):
        issuer.principal(challenge, signature, ())


def seed_members(owner):
    with sessionmaker(owner).begin() as db:
        for project in ("alpha", "bravo"):
            db.add(m.ProjectRow(id=project, name=project, org_id=ORG, policy_version="p1"))
        for uid in ("member", "other-person", "demo-staff", "foreign", "bad-sub", "unbound"):
            db.add(m.UserRow(
                id=uid, org_id="other" if uid == "foreign" else ORG,
                name="Synthetic", dept="QA", email="staff@example.invalid",
                oidc_issuer=None if uid == "unbound" else "https://issuer.invalid",
                oidc_subject="Ｄｅｖｅｌｏｐｅｒ１９６" if uid == "bad-sub" else "subject-" + uid,
            ))


def test_restricted_membership(home):
    from m2_registry import assigned

    with cluster(home) as (api, owner):
        seed_members(owner)
        params = dict(project="alpha", uid="member", role="DEVELOPER")
        with api.begin() as db:
            assert db.scalar(text("SELECT current_user")) == "ot196_api"
            db.execute(GRANT, params)
            db.execute(GRANT, params)
            db.execute(GRANT, dict(params, project="bravo"))
            assert assigned(db, "alpha") == {("member", "DEVELOPER")}
        for change in (
            dict(project="mall-core"), dict(project="_m2_principals"), dict(uid="foreign"),
            dict(uid="demo-staff"), dict(uid="bad-sub"), dict(uid="unbound"),
            dict(role=ROLE), dict(role="INDEPENDENT_SECURITY", project="bravo"),
        ):
            with pytest.raises(DBAPIError) as err, api.begin() as db:
                db.execute(GRANT, dict(params, **change))
            assert err.value.orig.sqlstate == "42501"
        for role in ("worker", "review"):
            engine = create_engine(home.database(role))
            try:
                for sql in (GRANT, REVOKE):
                    with pytest.raises(DBAPIError) as err, engine.begin() as conn:
                        conn.execute(sql, params)
                    assert err.value.orig.sqlstate == "42501"
            finally:
                engine.dispose()
        for query in ("DELETE FROM project_roles", "INSERT INTO project_roles DEFAULT VALUES",
                      "UPDATE users SET name='blocked'", "UPDATE project_roles SET role='OPS'",
                      "SELECT public.revoke_onboarded_project_roles('mall-core')"):
            with pytest.raises(DBAPIError) as err, api.begin() as db:
                db.execute(text(query))
            assert err.value.orig.sqlstate == "42501"
        with api.begin() as db:
            db.execute(REVOKE, params)
            assert not assigned(db, "alpha") and assigned(db, "bravo") == {("member", "DEVELOPER")}
            db.execute(GRANT, dict(params, uid="other-person", role="INDEPENDENT_SECURITY"))
        with owner.begin() as conn:
            conn.exec_driver_sql("INSERT INTO project_roles VALUES ('foreign', 'alpha', 'DEVELOPER')")
        with pytest.raises(DBAPIError) as err, api.begin() as db:
            db.execute(REVOKE, params)
        assert err.value.orig.sqlstate == "42501"


def test_concurrent_first_roles_across_projects(home):
    from m2_registry import assigned

    with cluster(home) as (api, owner), ThreadPoolExecutor(1) as pool:
        seed_members(owner)

        def second():
            with pytest.raises(DBAPIError) as err, api.begin() as db:
                db.execute(GRANT, dict(project="bravo", uid="member", role="INDEPENDENT_SECURITY"))
            return err.value.orig.sqlstate

        with api.begin() as db:
            db.execute(GRANT, dict(project="alpha", uid="member", role="DEVELOPER"))
            future = pool.submit(second)
            with owner.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                rt.wait(lambda: future.done() or conn.exec_driver_sql(
                    "SELECT EXISTS(SELECT FROM pg_locks WHERE locktype='advisory' AND NOT granted)"
                ).scalar_one())
                assert not future.done()
        assert future.result(timeout=5) == "42501"
        with api() as db:
            assert assigned(db, "alpha") == {("member", "DEVELOPER")} and not assigned(db, "bravo")


def test_strict_0009_audit(home):
    from m1_audit import audit

    with cluster(home) as (_, owner), owner.begin() as conn:
        assert audit(conn, "0009")["revision"] == "0009"
        signature = "public.grant_onboarded_project_role(text,text,text)"
        for sql in (
            "CREATE FUNCTION unapproved() RETURNS int SECURITY DEFINER LANGUAGE SQL AS 'SELECT 1'",
            f"GRANT EXECUTE ON FUNCTION {signature} TO PUBLIC",
            f"GRANT EXECUTE ON FUNCTION {signature} TO ot196_worker",
            f"ALTER FUNCTION {signature} SET search_path = public",
            f"ALTER FUNCTION {signature} OWNER TO ot196_owner",
            "ALTER ROLE ot196_onboarding LOGIN",
            "GRANT INSERT ON users TO ot196_api",
            "GRANT UPDATE ON users TO ot196_onboarding",
            "ALTER TABLE projects ALTER COLUMN onboarding SET DEFAULT '{}'::json",
        ):
            with pytest.raises(ValueError), conn.begin_nested():
                conn.exec_driver_sql(sql)
                audit(conn, "0009")
        assert audit(conn, "0009")["revision"] == "0009"


def local_transport(origin):
    """Route the one synthetic RFC1918 authority to real HTTP and Git on loopback."""
    from orchestrail_v2.delivery import builtin_gitlab

    port = urlsplit(origin).port
    assert origin == f"http://127.0.0.1:{port}"
    connect, run = socket.create_connection, builtin_gitlab.run_child

    def local(address, *args, **kwargs):
        if address == (HOST, port):
            address = ("127.0.0.1", port)
        assert address[0] == "127.0.0.1"
        return connect(address, *args, **kwargs)

    def git(argv, **kwargs):
        if "fetch" in argv:
            src = f"http://{HOST}:{port}/"
            assert argv[-2] == src + "crb/" + rt.REPO + ".git"
            argv = ["git", "-c", f"url.{origin}/.insteadOf={src}", *argv[1:]]
        assert "push" not in argv
        return run(argv, **kwargs)

    socket.create_connection = local
    builtin_gitlab.run_child = git


def worker():
    import m2_process
    from orchestrail_v2.node import temporal

    root = Path.cwd()
    role, control, preview, store, origin, _ = sys.argv[1:]
    assert root.is_relative_to(Path("/private/tmp"))
    local_transport(origin)
    if role == "relay":
        dispatch = temporal.relay_once

        def observed(factory, receiver):
            dispatch(factory, receiver)
            info = factory.kw["info"]
            pilot = info["pilot"]
            assert pilot.configs is info["scope"].configs
            assert pilot.adapters.keys() == pilot.configs.keys()
            assert all(not a.write_enabled for a in pilot.adapters.values())
            assert all(a._pairs == pilot.configs[k]["credentials"] for k, a in pilot.adapters.items())
            (root / "run" / f"seen-{pilot.generation}-{len(pilot.adapters)}").touch()

        temporal.relay_once = observed
        return m2_process.start()
    assert role == "m2-api"
    sys.path.insert(0, str(rt.ACCESS))
    import service
    import injection
    from orchestrail_v2.api import app
    import m2_runtime

    service.ROOT, service.PRIVATE, service.ORIGIN = root, root / "private", rt.ORIGIN
    injection.M2_RUNTIME["ORCHESTRAIL_NODE_CONTROL"] = control
    injection.PREVIEW, injection.STORAGE["ORCHESTRAIL_MINIO"] = preview, store
    service.configure(role)
    app.app = app.create_app()
    m2_runtime.serve(root, role)


@contextmanager
def independent(root, role, args):
    proc = subprocess.Popen(
        [sys.executable, "-IB", str(Path(__file__).resolve()), role, *args],
        cwd=root, env=dict(HOME=str(root), PATH=os.defpath, TMPDIR=str(root / "tmp"),
                          LANG="en_US.UTF-8"),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        yield proc
    finally:
        proc.terminate()
        try:
            output, error = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
        if output or error:
            pytest.fail("unexpected process diagnostic", pytrace=False)


def web_form(root, server):
    import injection

    data = injection.projects(root)[rt.PROJECT]
    repo = data["repos"][0]
    form = project(name=rt.PROJECT)
    form.update(origin=server.origin.replace("127.0.0.1", HOST), policy_version="v1")
    form["repos"][0].update(repo)
    for role, value in data["credentials"][rt.REPO].items():
        form["repos"][0][role + "_token"] = value
    form["member_bindings"][0].update(
        actor_id=rt.OWNER, rights={k + "_repos": [rt.REPO] for k in ("write", "accept", "deliver")}
    )
    form["command_profile"]["steps"] = data["admission"]["command_profile"]["steps"]
    # Keep the fixture outside the live vault. Only the API may install it.
    projects = root / "private/infra/projects"
    server.private.mkdir(mode=0o700)
    (projects / rt.PROJECT).rename(server.folder)
    dispatch = server.route

    def route(handler):
        if urlsplit(handler.path).path == "/api/v4/projects/1/repository/files/check.py/raw":
            assert handler.command == "GET"
            assert handler.headers["private-token"] == server.credentials[rt.REPO]["delivery"]
            server.calls.append(("GET", "REST"))
            return handler.respond(200, rt.SCRIPTS["check.py"].encode())
        return dispatch(handler)

    server.route = route
    return form


@contextmanager
def online(home, monkeypatch):
    import m2
    import injection

    root = home.ROOT
    (root / "server").mkdir(mode=0o700)
    with (rt.listening(root / "server") as server, rt.buckets() as bucket,
          cluster(home) as (api, owner), ExitStack() as stack):
        endpoint, ids, *_ = bucket
        args = rt.setup(home, server, endpoint, ids, False, monkeypatch)
        form = web_form(root, server)
        rt.enroll(home, ADMIN, ROLE)
        rt.enroll(home, "second-person", "DEVELOPER")
        rt.enroll(home, "second-reviewer", "INDEPENDENT_SECURITY")
        monkeypatch.setattr(m2, "Target", lambda *_: SimpleNamespace(connection=owner.begin))
        flag = root / "run/m2.stopped"
        rt.private(flag, "closed")
        assert m2.operate(root, ["provision-identities"], rt.answers("fixture", ORG, "PROVISION"))
        flag.unlink()
        assert not injection.projects(root)
        os.environ.update(injection.settings(root, "m2-api"), ORCHESTRAIL_LAB=str(root / "lab"))
        stack.enter_context(rt.process(home, endpoint, ids))
        control = stack.enter_context(rt.child(root, "control", args))
        node = stack.enter_context(rt.child(root, "node", args))
        relay = stack.enter_context(independent(root, "relay", args))
        app = stack.enter_context(independent(root, "m2-api", args))
        uds = root / "run/api.sock"

        def ready():
            with api() as db:
                status = db.get(m.Node, rt.engine.NODE)
                return (uds.is_socket() and (root / "run/seen-0-0").exists()
                        and status and rt.registry.status(status) == "ONLINE")

        rt.wait(ready, control, node, relay, app)

        def client(uid):
            connection = httpx.Client(
                base_url=rt.ORIGIN.replace("https:", "http:") + "/v2/",
                transport=httpx.HTTPTransport(uds=str(uds)), trust_env=False, timeout=30,
                headers={"X-Forwarded-Proto": "https", "Origin": rt.ORIGIN,
                         "Sec-Fetch-Site": "same-origin", "Cookie": session(api, uid)},
            )
            connection.app = SimpleNamespace(state=SimpleNamespace(session_factory=api))
            return stack.enter_context(connection)

        w = rt.Flow(client(rt.OWNER), server)
        w.root, w.admin, w.manager, w.form = root, sessionmaker(owner), client(ADMIN), form
        w.node, w.relay, w.api = node, relay, app
        yield w
        assert app.poll() is None and relay.poll() is None


def send(client, path, body, status=200, method="POST", **headers):
    headers.setdefault("Idempotency-Key", uuid4().hex)
    response = client.request(method, path, json=body, headers=headers)
    assert response.status_code == status, (response.status_code, path)
    return response.json()


def synced(w, number, count=1):
    assert generation(w.root / "private/infra/projects") == number
    rt.wait(lambda: (w.root / "run" / f"seen-{number}-{count}").exists(), w.api, w.relay)


def test_web_to_simulation(home, monkeypatch):
    with online(home, monkeypatch) as w:
        admin = w.manager
        assert admin.get("me").json()["capabilities"]["can_manage_project_onboarding"]
        assert admin.get(BASE).json()["items"] == []
        from test_web_project_onboarding import inspection

        probe = inspection(w.form)
        probe.update(target_branch=rt.TARGETS[rt.REPO], file_paths=["check.py"])
        result = send(admin, BASE + "/_draft/remote-inspect", probe)
        assert result["remote_writes"] == 0 and result["reviewed_files"][0]["found"]
        synced(w, 0, 0)
        assert send(admin, BASE, w.form, 201)["onboarding_status"] == "DRAFT"
        synced(w, 1)
        probe.pop("draft_connection")
        assert send(admin, ITEM + "/remote-inspect", probe)["remote_writes"] == 0
        result = send(admin, ITEM + "/verify", {})
        assert result["can_enable_simulation"] and result["remote_writes"] == 0
        assert len(result["repositories"][0]["checks"]) == 6
        assert all(method == "GET" for method, _ in w.server.calls)
        send(admin, ITEM + "/lifecycle", lifecycle("ENABLE_SIMULATION", 1))
        synced(w, 2)

        def supported():
            with w.factory() as db:
                return db.get(m.Node, rt.engine.NODE).supported_projects == [rt.PROJECT]

        rt.wait(supported, w.node)
        rt.develop(w)
        for _ in range(8):
            if w.get("/execution")["phase"] == "PREFLIGHT":
                break
            assert rt.drive(w.node, w.run)
        assert w.get("/execution")["phase"] == "PREFLIGHT"
        plan = w.step("delivery-preflight")
        receipt = w.step("deliveries/simulate", **{
            k: plan[k] for k in ("preflight_id", "decision_id", "binding_hash")
        })
        assert receipt["mode"] == "SIMULATION" and receipt["real_remote_writes"] == 0
        assert not receipt["can_enter_acceptance"] and not receipt["counts_as_success"]
        assert not w.server.writes and not w.server.cookies and not w.server.mrs[rt.REPO]
        task = dict(project_id=rt.PROJECT, title="Synthetic", goal="Review the change")
        send(admin, ITEM + "/lifecycle", lifecycle("DISABLE", 2))
        assert send(w.client, "tasks", task, 422)["error"]["code"] == "ADMISSION_BLOCKED"
        synced(w, 3)
        next_pair = PrivateDict(repo_key=rt.REPO)
        for field in ("delivery_token_id", "observer_token_id", "bot_user_id", "observer_bot_id"):
            next_pair[field] = w.form["repos"][0][field]
        for role in ("delivery", "observer"):
            next_pair[role + "_token"] = secrets.token_urlsafe()
        change = PrivateDict(expected_config_version=3, rotations=[next_pair], reason="renew")
        send(admin, ITEM + "/credentials/rotate", change)
        synced(w, 4)
        for role in ("delivery", "observer"):
            w.server.credentials[rt.REPO][role] = next_pair[role + "_token"]
        assert send(admin, ITEM + "/verify", {})["can_enable_simulation"]
        send(admin, ITEM + "/lifecycle", lifecycle("ENABLE_SIMULATION", 4))
        synced(w, 5)
        send(admin, ITEM + "/lifecycle", lifecycle("WITHDRAW", 5, confirm_project_id=rt.PROJECT))
        assert send(w.client, "tasks", task, 422)["error"]["code"] == "ADMISSION_BLOCKED"
        synced(w, 6, 0)
        assert not list((w.root / "private/infra/projects").iterdir()) and not w.server.writes
        with w.factory() as db:
            from m2_registry import assigned

            assert not assigned(db, rt.PROJECT)
            assert db.get(m.UserAccessRow, (rt.OWNER, w.path.split("/")[-1])).revoked


def test_direct197_routes_and_multiple_members(home, monkeypatch):
    with online(home, monkeypatch) as w:
        from m2_registry import reconcile

        for path, method in ((BASE, "PUT"), (BASE + "/_draft/verify", "POST"), (ITEM, "POST"),
                             (ITEM + "/verify", "PATCH"), (ITEM + "/delete", "POST"),
                             (ITEM + "/verify/", "POST"), (ITEM + "/credentials/rotate", "PUT")):
            send(w.manager, path, {}, 403, method)
        send(w.client, BASE, w.form, 403)
        send(w.manager, BASE, w.form, 403, Origin="https://other.invalid")
        send(w.manager, BASE, w.form, 403, **{"Sec-Fetch-Site": "cross-site"})
        send(w.manager, BASE, PrivateDict(w.form, real_delivery_allowed=True), 403)
        send(w.manager, BASE, PrivateDict(w.form, org_id="other"), 403)
        send(w.manager, BASE, PrivateDict(w.form, project_id="mall-core"), 403)
        send(w.manager, BASE + "/mall-core/verify", {}, 403)
        send(w.manager, ITEM + "/lifecycle", {"action": "ENABLE_REAL"}, 403)
        send(w.manager, "internal/nodes/heartbeat", {}, 403)
        data = project(2, name=rt.PROJECT)
        for repo in data["repos"]:
            repo["node_selector"] = rt.engine.NODE
        first, = data["member_bindings"]
        first["actor_id"] = rt.OWNER
        reviewers = [rt.SECURITY, "second-reviewer"]
        members = [first, dict(first, actor_id="second-person", gitlab_user_id=8)]
        members.extend(dict(actor_id=uid, project_role="INDEPENDENT_SECURITY") for uid in reviewers)
        data["member_bindings"] = members
        send(w.manager, BASE, PrivateDict(data, confirm_intranet_http_risk=False), 422)
        send(w.manager, BASE, PrivateDict(data, origin=w.server.origin), 422)
        misplaced = PrivateDict(data, member_bindings=[dict(first, actor_id=ADMIN)])
        send(w.manager, BASE, misplaced, 422)
        assert send(w.manager, BASE, data, 201)["repo_topology"] == "MULTI_REPO"
        with w.factory() as db:
            assert reconcile(db, w.root, rt.PROJECT, "check", reviewers)
        edit = dict(expected_config_version=1, member_bindings=[first])
        send(w.manager, ITEM, edit, method="PATCH")
        with w.factory() as db:
            assert reconcile(db, w.root, rt.PROJECT, "check", [])
        assert not w.server.calls


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    logging.captureWarnings(True)
    worker()
