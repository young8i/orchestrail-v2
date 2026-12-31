"""Native PG16 + HTTP Git + UDS review + independent relay, worker and CLI processes."""

from contextlib import contextmanager, ExitStack
from datetime import timedelta
import json
import os
from pathlib import Path
import runpy
import secrets
import select as io
import subprocess
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker

import m2_cli
from orchestrail_v2.api import engine, lab, test_activity
from orchestrail_v2.api.app import create_app
from orchestrail_v2.infra import storage
from orchestrail_v2.infra.database import engine_for
from orchestrail_v2.node import auth, registry
from orchestrail_v2.persistence import models as m
from orchestrail_v2.runner.process import unused_port
from orchestrail_v2.workspace import git
from test_generic_gitlab_flow import Flow
from test_generic_gitlab_server import PROJECT, OWNER, REPO, TARGETS, listening, seed
from test_generic_repo_workspace import SCRIPTS
from test_mn01_fullstack import ACCESS, private
from test_mn01_review import (
    buckets,
    device,
    home as installation,
    process,
    provision,
    ORIGIN,
)
from test_wave1 import binding

home = installation
SECURITY = "review-person"
ORG = "org-1"


def answers(*args):
    sequence = iter(args)
    return lambda _: next(sequence)


def enroll(service, actor, role, *, subject=None, key=None):
    import m2_registry

    key = key or ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    reader = answers(
        service.ISSUER,
        subject or "subject-" + actor,
        actor,
        ORG,
        role,
        point.hex(),
        "BIND",
    )
    assert m2_registry.bind(service.PRIVATE, reader)
    return key


def setup(home, server, endpoint, ids, managed, monkeypatch, fault=None):
    import injection
    import m1_project
    import m2

    root = home.ROOT
    private_dir = home.PRIVATE
    owner = device(private_dir, "device.pub")
    developer = enroll(home, OWNER, "DEVELOPER")
    enroll(home, SECURITY, "INDEPENDENT_SECURITY")
    from device import Device

    bound = Device(private_dir, ORIGIN)
    challenge = secrets.token_bytes()
    for key, expected in [
        (owner, (home.SUBJECT, "DEVELOPER")),
        (developer, ("subject-" + OWNER, "DEVELOPER", ORG)),
    ]:
        signature = key.sign(challenge, ec.ECDSA(hashes.SHA256()))
        assert (
            bound.principal(challenge, signature, (home.SUBJECT, "DEVELOPER"))
            == expected
        )
    for name in ("client", "state"):
        private(private_dir / name, secrets.token_hex(32))
    runpy.run_path(str(ACCESS / "setup.py"))["tls"](private_dir, "issuer", "127.0.0.1")
    infra = private_dir / "infra"
    for name, val in (
        ("CLEAN_ACCESS_KEY", ids["clean"]),
        ("CLEAN_SECRET_KEY", secrets.token_hex()),
    ):
        private(infra / "clean" / name, val)
    monkeypatch.setitem(injection.STORAGE, "ORCHESTRAIL_MINIO", endpoint)
    (infra / "storage/ORCHESTRAIL_MINIO").write_text(endpoint)
    control, preview = ("http://127.0.0.1:" + str(unused_port()) for _ in range(2))
    assert control != preview
    monkeypatch.setitem(injection.M2_RUNTIME, "ORCHESTRAIL_NODE_CONTROL", control)
    monkeypatch.setattr(injection, "PREVIEW", preview)
    m2.prepare(root, answers(engine.NODE, ORG, secrets.token_hex(32), "ISOLATED"))
    monkeypatch.setattr(m1_project, "ORIGIN", server.origin)
    command = """from pathlib import Path
assert Path('a.txt').read_text() == 'updated'
assert Path('after.txt').read_text() == 'added'
assert not Path('before.txt').exists()
print('check passed')
"""
    if fault == "timeout":
        command = "import time\ntime.sleep(5)"
    elif fault == "environment":
        command = "print('connection refused')\nraise SystemExit(1)"
    elif fault == "quarantine":
        command = "print('password=' + 'x'*18)"
    monkeypatch.setitem(SCRIPTS, "check.py", command)
    server.setup(enabled=False, managed=managed)
    file = server.folder / "project.json"
    data = json.loads(file.read_bytes())
    data["admission"].update(report=True, read_allowed=True)
    if not managed:
        data["admission"].pop("preview_mode")  # exercise the actual default
    for step in data["admission"]["command_profile"]["steps"]:
        step["argv"][0] = "python3"
        if fault == "timeout":
            step["timeout_seconds"] = 1
    file.write_text(json.dumps(data))
    server.private.rename(infra / "projects")
    return [
        control,
        preview,
        endpoint,
        server.origin,
        m2_cli.install(root, REPO, ORG, OWNER, direct=fault == "direct"),
    ]


@contextmanager
def child(root, role, args):
    proc = subprocess.Popen(
        [
            sys.executable,
            "-IB",
            str(Path(__file__).with_name("m2_process.py")),
            role,
            *args,
        ],
        cwd=root,
        env=dict(
            HOME=str(root),
            PATH=os.defpath,
            TMPDIR=str(root / "tmp"),
            LANG="en_US.UTF-8",
        ),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        if role == "m2-api":
            assert proc.wait(timeout=20) == 0
        yield proc
    finally:
        proc.stdin.close()
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
        err = proc.stderr.read()
        if err:
            pytest.fail("unexpected isolated process diagnostic", pytrace=False)
        assert not proc.stdout.read()
        proc.stderr.close()
        proc.stdout.close()


def drive(node, action):
    node.stdin.write((action + "\n").encode())
    node.stdin.flush()
    assert io.select([node.stdout], [], [], 50)[0]
    result = node.stdout.readline()
    assert result in (b"ok\n", b"idle\n")
    return result == b"ok\n"


def wait(check, *processes):
    for _ in range(240):
        assert all(p.poll() is None for p in processes)
        if check():
            return
        time.sleep(0.1)
    pytest.fail("missing checkpoint")


class Provider:
    def __init__(self, issuer):
        self.claims = dict(
            iss=issuer, sub="subject-" + OWNER, roles=["DEVELOPER"], org_id=ORG
        )

    async def authorize_access_token(self, request):
        return dict(id_token=secrets.token_urlsafe(), userinfo=self.claims)


def enable_direct(root):
    import m2

    return m2.operate(root, ["enable-direct"], answers(
        "synthetic", PROJECT, SECURITY, "enable-direct", ORG, OWNER, REPO, engine.NODE,
        "engineer/text-model", "e1746 SIMULATION",
    ))


@contextmanager
def business(home, monkeypatch, managed=False, fault=None):
    import injection
    import m2_runtime

    root = home.ROOT
    (root / "server").mkdir(mode=0o700)
    with (
        listening(root / "server") as server,
        buckets() as bucket,
        provision(home) as api_db,
        ExitStack() as stack,
    ):
        endpoint, ids, checks, _, objects = bucket
        args = setup(home, server, endpoint, ids, managed, monkeypatch, fault)
        owner = engine_for(home.database("owner"))
        stack.callback(owner.dispose)
        # Temporary until W-3 updates the offline m2.operate revision gate.
        # This fixture owns an isolated native PG cluster. Never stamp revisions.
        with owner.connect() as conn:
            assert conn.dialect.server_version_info[:2] == (16, 16)
            assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0009"
        subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "0008"],
            env=dict(os.environ, ORCHESTRAIL_DATABASE_URL=home.database("owner")),
            check=True, capture_output=True,
        )
        with owner.connect() as conn:
            assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0008"
        admin = sessionmaker(owner)
        # Exercise the operator transaction without opening any deployment or console.
        import m2

        monkeypatch.setattr(
            m2, "Target", lambda *_: SimpleNamespace(connection=owner.begin)
        )
        writes = []

        @event.listens_for(owner, "before_cursor_execute")
        def record(_conn, _cursor, statement, *_):
            verb = statement.lstrip().split(maxsplit=1)[0].upper()
            if verb != "SELECT":
                writes.append(verb)

        def manage(action):
            return m2.operate(
                root, [action], answers("synthetic", PROJECT, SECURITY, action)
            )

        with admin.begin() as db:
            assert (
                db.connection()
                .exec_driver_sql("SELECT current_setting('server_version_num')")
                .scalar_one()
                == "160016"
            )
        assert not manage("check")
        assert not writes
        assert manage("register") and "INSERT" in writes
        writes.clear()
        assert manage("check") and not writes
        assert manage("register") and writes == ["LOCK"]
        with admin.begin() as db:
            assert (
                db.get(m.ProjectRow, PROJECT).admission["real_delivery_allowed"]
                is False
            )
        if fault == "direct":
            import hashlib
            import direct197
            import engineer197
            import model_http197

            account = root / "account"
            monkeypatch.setattr(engineer197, "ACCOUNT", account)
            monkeypatch.setattr(engineer197, "CLI_SHA", args[-1])
            for module in (engineer197, direct197):
                monkeypatch.setattr(module, "APP", root)
                monkeypatch.setattr(module, "CLI", account / ".engineer/bin/engineer")
            monkeypatch.setattr(direct197, "OUTPUT_DIR", str(account / ".local/share/engineer/tool-output/*"))
            monkeypatch.setattr(model_http197, "AUTHORITY", hashlib.sha256(b"192.0.2.1:80").hexdigest())
            assert enable_direct(root)
        event.remove(owner, "before_cursor_execute", record)
        assert not server.calls
        with child(root, "m2-api", args):
            pass
        review = stack.enter_context(process(home, endpoint, ids))
        assert storage.socket_path().stat().st_mode & 0o777 == 0o600
        os.environ.update(injection.settings(root, "m2-api"))
        os.environ.update(
            ORCHESTRAIL_EXECUTION="true",
            ORCHESTRAIL_LAB=str(root / "lab"),
            ORCHESTRAIL_AI_EXECUTOR="cli_agent",
            ORCHESTRAIL_AI_MODEL="engineer/text-model",
            ORCHESTRAIL_OIDC_ISSUER=home.ISSUER,
            ORCHESTRAIL_OIDC_STATE_SECRET=secrets.token_hex(),
        )
        provider = Provider(home.ISSUER)
        os.environ["ORCHESTRAIL_PUBLIC_ORIGIN"] = ORIGIN
        app = create_app(home.database("api"), env="production", oidc=provider)
        stack.callback(app.state.engine.dispose)
        stack.callback(app.state.pilot.close)
        m2_runtime.assemble(root, "m2-api", app.state.session_factory, app.state.pilot)
        app.state.m2 = True
        home.protect(app, ORIGIN)
        assert storage.check()
        assert checks == [("clean", 403), ("quarantine", 403)]
        control = stack.enter_context(child(root, "control", args))
        node = stack.enter_context(child(root, "node", args))
        relay = stack.enter_context(child(root, "relay", args))

        def ready():
            with api_db() as db:
                row = db.get(m.Node, engine.NODE)
                return row and registry.status(row) == "ONLINE"

        wait(ready, control, node, relay)
        with api_db() as db:
            row = db.get(m.Node, engine.NODE)
            assert row.temporal_task_queue == registry.queue(engine.NODE)
            assert (
                row.deployment_mode == "LOCAL_ISOLATED"
                and row.supported_projects == [PROJECT]
            )
            assert registry.PLAY in row.browser_runners
        assert drive(node, "check")
        client = stack.enter_context(
            TestClient(app, base_url=ORIGIN + "/v2/", headers={"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"})
        )
        assert client.get("auth/oidc/callback").is_success
        assert client.get("health").json()["real_delivery_enabled"] is False
        w = Flow(client, server)
        w.node, w.relay, w.admin, w.provider = node, relay, admin, provider
        w.control, w.review, w.objects, w.root = args[0], review, objects, root
        yield w


def dispatched(w, command):
    def ack():
        with w.factory() as db:
            run = db.get(m.TaskRunRow, w.run)
            assert not run.last_node_error
            return db.scalar(
                select(m.OutboxRow.id).filter_by(
                    run_id=w.run, command_type=command, dispatch_status="ACKED"
                )
            )

    wait(ack, w.node, w.relay)


def submit(w, *, check_grant=False):
    from m2_engineer import authorize
    import injection

    assert w.client.get("projects").json()["items"][0]["project_id"] == PROJECT
    result = w.submit(False)
    w.run = result["run_id"]
    if check_grant:
        time.sleep(2.5)  # cross a relay polling interval without any grant
        with w.admin.begin() as db:
            assert not db.get(m.TaskRunRow, w.run).workflow_id
            assert not w.server.calls
    with w.admin.begin() as db:
        run = db.get(m.TaskRunRow, w.run)
        assert (
            run.temporal_namespace == injection.NAMESPACE
            and run.dispatch_mode == "TEMPORAL"
        )
        assert authorize(
            w.root,
            db,
            answers(
                w.run,
                run.task_id,
                PROJECT,
                ORG,
                OWNER,
                run.revision_id,
                engine.NODE,
                "v1",
                REPO,
                "PLAN DEV REVIEW",
                "3",
                "3600",
                "SIMULATION",
            ),
        )
    dispatched(w, "PLAN")
    assert w.server.authenticated == {REPO}
    tree = git.linked(lab.root(), w.run, REPO, PROJECT)
    assert lab.git(tree, "rev-parse", "HEAD") == w.server.initial[REPO]
    assert not lab.git(tree, "remote") and not lab.git(tree, "branch", "--show-current")
    return tree


def develop(w):
    tree = submit(w)
    assert drive(w.node, w.run)
    assert w.get()["task"]["stage_label"] == "WAITING_PLAN"
    w.post(*binding(w.get()), 202)
    dispatched(w, "DEVELOP")
    assert drive(w.node, w.run) and drive(w.node, w.run)
    assert w.get("/execution")["phase"] == "WRITE_GRANT_MISSING"
    assert lab.git(tree, "rev-parse", "HEAD") == w.server.initial[REPO]
    w.step("repo-write-grants", repo_keys=[REPO], reason="approved")
    assert drive(w.node, w.run)
    assert w.get("/execution")["phase"] == "TEST"
    assert (tree / "a.txt").read_text() == "updated"
    assert (tree / "after.txt").read_text() == "added"
    assert not (tree / "before.txt").exists()
    return tree


@pytest.mark.parametrize("managed", [False, True], ids=["headless", "managed"])
def test_step2(home, monkeypatch, managed):
    with business(home, monkeypatch, managed) as w:
        tree = develop(w)
        for _ in range(7):
            if w.get("/execution")["phase"] != "TEST":
                break
            assert drive(w.node, w.run)
        assert w.get("/execution")["phase"] == "REVIEW"
        assert drive(w.node, w.run)
        with w.factory() as db:
            assert [
                (a.role_profile, a.error_code)
                for a in db.scalars(select(m.Usage).filter_by(run_id=w.run))
                if a.status != "SUCCEEDED"
            ] == []
        assert w.get("/execution")["phase"] == "PREFLIGHT"
        with w.factory() as db:
            x = db.get(m.Execution, w.run)
            report = x.data["reports"][-1]
            review = x.data["reviews"][-1]
            assert review["verdict"] == "PASS" and not review["blocking_issues"]
            assert (
                review["reviewed_commits_map"]
                == report["tested_commits_map"]
                == {REPO: lab.git(tree, "rev-parse", "HEAD")}
            )
            assert (
                report["outcome_category"] == "PASS"
                and not report["counts_against_fix_limit"]
            )
            slots = ["build", "unit_test"] + (
                ["preview_start", "preview_healthcheck"] if managed else []
            )
            assert [s["slot"] for s in report["command_steps"]] == slots
            assert all(s["status"] == "PASS" for s in report["command_steps"])
            usages = db.scalars(
                select(m.Usage).filter_by(run_id=w.run).order_by(m.Usage.step_no)
            ).all()
            assert [a.role_profile for a in usages] == [
                "PLANNER",
                "CODER",
                "INDEPENDENT_REVIEWER",
            ]
            assert all(
                a.executor_mode == "cli_agent"
                and a.status == "SUCCEEDED"
                and a.input_tokens == 333
                and a.output_tokens == 123
                for a in usages
            )
        assert len(list((home.ROOT / "run/engineer-sessions").iterdir())) == 3
        if managed:
            assert report["browser_run"]["runner_mode"] == "playwright_chromium"
            assert report["browser_run"]["finished_cleanly"]
            assert report["ac_results"][0]["sanitized_screenshots"]
            path = ORIGIN + "/preview/" + report["lease_id"] + "/"
            assert w.client.get(path).status_code == 200
            w.setting(preview=False)
            assert w.client.get(path).status_code == 403
            w.setting(preview=True)
        else:
            assert (
                not report["browser_run"]
                and not report["ac_results"][0]["sanitized_screenshots"]
            )
        if not managed:
            # Even after PASS, the exact reviewed working tree is mandatory.
            edited = tree / "a.txt"
            original = edited.read_bytes()
            edited.write_bytes(b"later edit")
            assert (
                w.step("delivery-preflight", 409)["error"]["code"]
                == "APPROVAL_BINDING_INVALIDATED"
            )
            edited.write_bytes(original)
        plan = w.step("delivery-preflight")
        assert (
            plan["ready"]
            and plan["repositories"][0]["target_branch"] == TARGETS[REPO] != "main"
        )
        receipt = w.step(
            "deliveries/simulate",
            **{k: plan[k] for k in ("preflight_id", "decision_id", "binding_hash")},
        )
        assert (
            receipt["real_remote_writes"] == 0
            and receipt["can_enter_acceptance"] is False
        )
        assert not receipt["counts_as_success"] and receipt["mode"] == "SIMULATION"
        assert all(
            not row["mr_url"] and not row["mr_ref"] and not row["real_remote_writes"]
            for row in receipt["repositories"]
        )
        with w.factory.begin() as db:
            assert db.get(m.Execution, w.run).phase == "SIMULATED"
            assert len(db.get(m.ProjectRow, "mall-core").repositories) == 2
            assert not db.scalar(select(m.TaskRow.id).filter_by(project_id="mall-core"))
            if managed:
                lease = db.get(m.TestServiceLeaseRow, report["lease_id"])
                assert lease.expires_at - lease.ready_at == timedelta(hours=24)
                lease.expires_at = m.utcnow() - timedelta(seconds=1)
                lease.ready_at = lease.expires_at - timedelta(hours=24)
        if managed:
            assert w.client.get(path).status_code == 404
            assert drive(w.node, "reap")
        assert not w.server.writes and not w.server.cookies and not w.server.mrs[REPO]
        assert (
            seed(w.server.paths[REPO], "for-each-ref", "--format=%(objectname)")
            == w.server.initial[REPO]
        )


@pytest.mark.parametrize("fault", ["timeout", "environment", "quarantine"])
def test_interruption_never_charges_or_advances(home, monkeypatch, fault):
    with business(home, monkeypatch, fault=fault) as w:
        develop(w)
        assert drive(w.node, w.run)
        if fault != "quarantine":
            assert drive(w.node, w.run)
        with w.factory() as db:
            x = db.get(m.Execution, w.run)
            r = db.get(m.TaskRunRow, w.run)
            assert db.get(m.TaskRevisionRow, r.revision_id).fix_rounds_used == 0
            assert not db.scalar(select(m.FixRoundRow.id).filter_by(run_id=w.run))
            reports = x.data["reports"]
            assert len(reports) == (1 if fault == "quarantine" else 2)
            assert all(not item["counts_against_fix_limit"] for item in reports)
            assert not x.data["reviews"]
            status = reports[-1]["command_steps"][0]["status"]
            if fault == "quarantine":
                assert x.phase == "EVIDENCE_INCOMPLETE" and status == "QUARANTINED"
            else:
                assert x.phase == "ENV_INTERRUPTED"
                assert status == (
                    "COMMAND_TIMEOUT" if fault == "timeout" else "ENV_COMMAND_ERROR"
                )
        assert not w.server.writes
        if fault == "quarantine":
            assert (
                w.step("delivery-preflight", 422)["error"]["code"]
                == "QUARANTINE_EVIDENCE_BLOCKED"
            )
            assert all(b"password" not in data for data in w.objects.values())
            restricted_access(w)


def login(w, role, uid):
    w.provider.claims.update(sub="subject-" + uid, roles=[role], org_id=ORG)
    other = TestClient(
        w.client.app, base_url=ORIGIN + "/v2/", headers={"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
    )
    assert other.get("auth/oidc/callback").is_success
    return other


def restricted_access(w):
    from orchestrail_v2.api.auth import COOKIE

    with w.factory.begin() as db:
        r = db.get(m.TaskRunRow, w.run)
        task = db.get(m.TaskRow, r.task_id)
        x = db.get(m.Execution, w.run)
        key = test_activity.artifact(
            db, task, r, x.data, "A1", 1, b"password=hidden", True
        )
        copy = test_activity.artifact(db, task, r, x.data, "A1", 1, b"sanitized", False)
    assert w.objects["/evidence-quarantine/" + key].startswith(b"Restricted capture ")
    assert w.objects["/evidence-clean/" + copy] == b"sanitized"
    with pytest.raises(RuntimeError):
        lab.blob(storage.RESTRICTED, key)
    path = "/v2/quarantine/" + key
    assert w.review.get(path).status_code == 401

    def headers(client):
        return {"cookie": COOKIE + "=" + client.cookies.get(COOKIE, path="/v2")}

    assert w.review.get(path, headers=headers(w.client)).status_code == 403
    security = login(w, "INDEPENDENT_SECURITY", SECURITY)
    try:
        assert security.get(ORIGIN + path).status_code == 403
        assert security.get(ORIGIN + path + "?copy=true").content == b"sanitized"
        result = w.review.get(path, headers=headers(security))
        assert result.status_code == 200 and "password" not in result.text
        body = result.json()
        assert body["replacement_artifact_id"] == copy
        verify = dict(
            step_id=body["step_id"],
            tested_commits_hash=body["tested_commits_hash"],
            replacement_artifact_id=copy,
            passed=True,
            review_note="verified",
        )
        approval = ORIGIN + path + "/verify-copy"
        assert w.client.post(approval, json=verify).status_code == 403
        assert security.post(
            approval, json=verify, headers={"Idempotency-Key": uuid4().hex}
        ).json()["verified"]
        assert w.review.get(path, headers=headers(security)).status_code == 404
        with w.factory() as db:
            assert db.get(m.ArtifactRow, key).sanitization_status == "REPLACED"
            assert {"quarantine-read", "quarantine-copy-read"} <= set(
                db.scalars(
                    select(m.AuditRow.action).filter_by(
                        task_id=task.id, actor_id=SECURITY
                    )
                )
            )
    finally:
        security.close()


def test_api_private_channel_and_revoke(home, monkeypatch):
    import m2_registry

    with business(home, monkeypatch) as w:
        target = "/v2/internal/nodes/heartbeat"
        body = json.dumps(
            dict(
                node_id=engine.NODE,
                active_runs=0,
                docker_ready=False,
                browser_runners=[registry.PLAY],
                active_lease_ids=[],
            )
        ).encode()
        assert w.client.post(ORIGIN + target, content=body).status_code == 403
        with httpx.Client(base_url=w.control, trust_env=False) as private_client:
            assert private_client.get("/v2/health").status_code == 403
            signed = auth.signed(engine.NODE, target, body)
            for key in (
                "origin",
                "cookie",
                "sec-fetch-site",
                "referer",
                "x-actor-id",
                "authorization",
            ):
                assert (
                    private_client.post(
                        target, headers={**signed, key: "x"}, content=body
                    ).status_code
                    == 403
                )
            stale = dict(signed)
            stale["X-Node-Time"] = str(int(time.time()) - 300)
            stale["X-Node-Signature"] = auth.mac(
                auth.trust(engine.NODE)["key"],
                engine.NODE,
                target,
                stale["X-Node-Time"],
                stale["X-Node-Nonce"],
                body,
            )
            assert (
                private_client.post(target, headers=stale, content=body).status_code
                == 403
            )
            for key, value in (("X-Node-Time", "0"), ("X-Node-Signature", "0" * 64)):
                assert (
                    private_client.post(
                        target, headers={**signed, key: value}, content=body
                    ).status_code
                    == 403
                )
            assert private_client.post(target, headers=signed, content=body).is_success
            assert (
                private_client.post(target, headers=signed, content=body).status_code
                == 403
            )
        for claim in [
            dict(sub=home.SUBJECT),
            dict(org_id=home.ORG),
            dict(roles=["DEVELOPER", "OPS"]),
            dict(iss="https://other.invalid"),
            dict(roles=["INDEPENDENT_SECURITY"]),
        ]:
            before = w.provider.claims.copy()
            w.provider.claims.update(claim)
            assert w.client.get("auth/oidc/callback").status_code == 401
            w.provider.claims = before
        for body in (
            dict(project_id="mall-core"),
            dict(project_id="other-project"),
            dict(project_id=PROJECT, target_repo_keys=["order-api"]),
        ):
            assert w.client.post("tasks", json=body).status_code == 403
        assert (
            w.client.post(
                "tasks", json=dict(project_id=PROJECT, delivery_mode="REAL")
            ).status_code
            == 403
        )
        from m2 import operate

        # A changed local definition cannot update the project on a dry run.
        path = w.root / "private/infra/projects" / PROJECT / "project.json"
        original = path.read_bytes()
        config = json.loads(original)
        config["name"] = secrets.token_hex(6)
        path.write_text(json.dumps(config))
        with pytest.raises(ValueError):
            operate(w.root, ["check"], answers("synthetic", PROJECT, SECURITY))
        assert w.client.post("tasks", json=dict(project_id=PROJECT)).status_code == 403
        with w.admin.begin() as db:
            assert db.get(m.ProjectRow, PROJECT).name == json.loads(original)["name"]
        path.write_bytes(original)
        assert operate(w.root, ["check"], answers("synthetic", PROJECT, SECURITY))
        assert operate(
            w.root, ["withdraw"], answers("synthetic", PROJECT, SECURITY, "withdraw")
        )
        assert w.client.get("me").status_code == 401
        assert w.client.get("auth/oidc/callback").status_code == 401
        with w.admin.begin() as db, pytest.raises(ValueError):
            m2_registry.reconcile(db, w.root, PROJECT, "register", SECURITY)
        assert not w.server.calls


@pytest.mark.parametrize(
    "fault", ["missing", "wrong", "expired", "withdrawn", "other_namespace"]
)
def test_handoff_rejects_before_cli_no_anonymous_fetch(home, monkeypatch, fault):
    import m2_engineer
    from orchestrail_v2.workspace import staging

    with business(home, monkeypatch) as w:
        tree = submit(w, check_grant=fault == "withdrawn")
        before = list(w.server.calls)
        with w.admin.begin() as db:
            r = db.get(m.TaskRunRow, w.run)
            snap = dict(r.workspace_snapshot)
            if fault == "missing":
                snap.pop("staged")
                tree.rename(tree.with_name("missing"))
            if fault == "wrong":
                snap["heads"] = {REPO: "a" * 40}
            if fault == "expired":
                issued = int(time.time()) - staging.TTL - 10
                task = db.get(m.TaskRow, r.task_id)
                project = db.get(m.ProjectRow, PROJECT)
                snap["staged"] = dict(
                    issued=issued,
                    tag=staging.tag(task, project, r, snap["heads"], issued),
                )
            if fault == "withdrawn":
                assert m2_engineer.authorize(
                    w.root, None, answers(w.run, "REVOKE"), revoke=True
                )
            if fault == "other_namespace":
                r.temporal_namespace = "default"
            r.workspace_snapshot = snap
        assert drive(w.node, w.run) == (fault != "other_namespace")
        assert not (w.root / "run/engineer-sessions").exists()
        with w.factory() as db:
            run = db.get(m.TaskRunRow, w.run)
            if fault == "withdrawn":
                assert (
                    db.get(m.TaskRow, run.task_id).stage_label == "AI_RETRYABLE_BLOCKED"
                )
            elif fault != "other_namespace":
                assert run.last_node_error["reason"] == "INVALID_HANDOFF"
            assert not db.scalar(select(m.PlanVersionRow.id).filter_by(run_id=w.run))
        assert w.server.calls == before and not w.server.writes


def test_stage_binding_and_owner_authority(home, monkeypatch):
    from m2_engineer import Business
    from m2_runtime import Scope
    from orchestrail_v2.ai import port
    from orchestrail_v2.ai.drivers import engineer
    from orchestrail_v2.workspace import planning

    with business(home, monkeypatch) as w:
        submit(w)
        before = list(w.server.calls)
        grant_path = w.root / "run/engineer-grants" / w.run
        real = json.loads(grant_path.read_bytes())
        cli = Business(w.root)
        with w.admin() as db:
            db.info["scope"] = Scope(w.root, "node")
            run = db.get(m.TaskRunRow, w.run)
            task = db.get(m.TaskRow, run.task_id)
            project = db.get(m.ProjectRow, PROJECT)
            revision = db.get(m.TaskRevisionRow, run.revision_id)
            scope = planning.context(project, run, [REPO], task=task)
            job = SimpleNamespace(
                run=run.id,
                task=task.id,
                project=PROJECT,
                org=ORG,
                driver="cli_agent",
                model=engineer.MODEL,
                phase="PLANNING",
                profile=port.PlannerProfile,
                command=True,
                context=dict(
                    scope,
                    goal=revision.goal,
                    criteria=json.loads(revision.acceptance_criteria_json),
                ),
            )

            def permitted():
                return cli.permitted(db, job, task, project, revision, None)

            assert permitted()
            for change in (
                dict(stages=["DEV", "REVIEW"]),
                dict(issued=real["expires"] + 1),
                dict(expires=real["issued"]),
                dict(expires=real["issued"] + 86401),
                dict(org="other-organization"),
                dict(owner="other-person"),
                dict(project="other-project"),
                dict(task=uuid4().hex),
                dict(repositories=[]),
                dict(repositories=[REPO, "extra"]),
                dict(policy="v2"),
                dict(budget="0"),
                dict(budget="4"),
                dict(run=uuid4().hex),
                dict(namespace="default"),
                dict(principal="other"),
                dict(binding="other"),
                dict(login="other"),
            ):
                grant_path.write_text(json.dumps(real | change))
                assert not permitted()
            grant_path.write_text(json.dumps(real))
            assert permitted()
            job.context["goal"] = "password=" + secrets.token_urlsafe()
            assert not permitted()
            job.context["goal"] = revision.goal
            job.driver = "deterministic"
            assert not permitted()
            job.driver = "cli_agent"
            auth_path = w.root / "model-m2" / ORG / OWNER / "data/engineer/auth.json"
            auth_path.rename(auth_path.with_suffix(".removed"))
            assert not permitted()
            auth_path.with_suffix(".removed").rename(auth_path)
            assert permitted()
            user = db.get(m.UserRow, OWNER)
            user.oidc_subject = "different-person"
            assert not permitted()
            db.rollback()
        assert (
            w.server.calls == before and not (w.root / "run/engineer-sessions").exists()
        )


def test_m1_stage_to_m2_same_named_repository_never_grants_access(home, monkeypatch):
    from test_m1_project import KEY, stage, material
    from orchestrail_v2.api.auth import COOKIE, issue
    from orchestrail_v2.infra.gitlab import configured
    import direct197
    import injection
    import m2
    import m2_registry
    import m2_runtime

    root = home.ROOT
    device(home.PRIVATE, "device.pub")
    enroll(home, SECURITY, "INDEPENDENT_SECURITY")
    for tenant in ("alpha", "bravo"):
        actor = "person-" + tenant
        enroll(home, actor, "DEVELOPER")
        stage(
            root,
            "https://" + tenant + ".invalid",
            material(),
            project=tenant,
            person=actor,
        )
    m2.prepare(root, answers("runner", ORG, secrets.token_hex(), "ISOLATED"))
    with provision(home) as factory, ExitStack() as stack:
        owner = engine_for(home.database("owner"))
        stack.callback(owner.dispose)
        admin = sessionmaker(owner)
        with admin.begin() as db:
            for tenant in ("alpha", "bravo"):
                assert m2_registry.reconcile(db, root, tenant, "register", SECURITY)
            values = {}
            issue(
                db,
                "person-alpha",
                SimpleNamespace(
                    set_cookie=lambda key, value, **kw: values.update({key: value})
                ),
                True,
            )
        os.environ.update(injection.isolated(root, "m2-api"))
        monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
        pilot = configured(False)
        stack.callback(pilot.close)
        scope = m2_runtime.assemble(root, "m2-api", factory, pilot)
        req = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(session_factory=factory)),
            cookies={COOKIE: values[COOKIE]},
            scope={"raw_path": b"/v2/tasks"},
            method="POST",
            url=SimpleNamespace(path="/v2/tasks"),
        )
        body = dict(project_id="alpha", target_repo_keys=[KEY])
        assert direct197.scoped_write(req, body)
        assert not direct197.scoped_write(req, dict(body, project_id="bravo"))
        assert not direct197.scoped_write(
            req, dict(body, payload={"project_id": "bravo"})
        )
        assert not direct197.scoped_write(req, dict(body, delivery_mode="REAL"))
        with factory() as db:
            record = db.get(m.ProjectRow, "alpha")
            assert not scope.allowed(
                db, dict(id="person-alpha", org_id="other"), record, "DEVELOPER"
            )
            assert not scope.allowed(
                db, dict(id="person-bravo", org_id=ORG), record, "DEVELOPER"
            )
            assert not scope.allowed(
                db, dict(id=SECURITY, org_id=ORG), record, "DEVELOPER"
            )
