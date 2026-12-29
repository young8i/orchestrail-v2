"""mn01 only. Disposable PG16, credentials, UDS, loopback issuer, nginx and actual WebKit."""

from contextlib import ExitStack, contextmanager
import json
import logging
import os
from pathlib import Path
import pwd
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from sqlalchemy import select
import uvicorn

HERE = Path(__file__).resolve().parent
RUNTIME = Path(sys.executable).resolve().parents[1]
PG = RUNTIME / "pg/Cellar/postgresql@16/16.16/bin"
sys.path[:0] = [str(HERE), str(RUNTIME / "src"), str(RUNTIME / "deploy/mn01/access")]
import service as s  # noqa: E402
import setup as setup196  # noqa: E402
from engineer196_fixture import LocalDemo, cancellation, check, eng  # noqa: E402


@contextmanager
def child(command, env, stop=signal.SIGTERM):
    with subprocess.Popen(
        command,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as p:
        try:
            yield p
        finally:
            if p.poll() is None:
                p.send_signal(stop)
                try:
                    p.wait(8)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


@contextmanager
def start(app, **opts):
    server = uvicorn.Server(
        uvicorn.Config(app, access_log=False, log_config=None, **opts)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        check(server.started)
        yield
    finally:
        server.should_exit = True
        thread.join(5)


def exercise(root, stack):
    os.chdir(root)
    for path in ("private", "run", "tmp", "lab"):
        Path(path).mkdir(mode=0o700)
    for port in (28543, 28544):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
    env = dict(
        PATH="/usr/bin:/bin",
        HOME=str(root),
        TMPDIR=str(root / "tmp"),
        LANG="en_US.UTF-8",
    )
    os.environ.clear()
    os.environ.update(env)
    pg_env = env | dict(DYLD_LIBRARY_PATH=str(RUNTIME / "pg/deps"))
    shutil.copy(RUNTIME / "alembic.ini", root)
    Path("migrations").symlink_to(RUNTIME / "migrations")
    Path("frontend").symlink_to(HERE.parent / "frontend")
    shutil.copy(HERE / "access196_browser.js", "browser.js")
    s.ROOT = root
    s.PRIVATE = root / "private"
    s.ORIGIN = "https://127.0.0.1:28543"
    s.ISSUER = "https://127.0.0.1:28544"
    s.SUBJECT = "fixture-only"
    s.NODE = "fixture-node"
    original = s.project
    s.project = lambda db, uid, subject, issuer: original(
        db, "fixture196", subject, issuer
    )
    import secrets

    for name in ("client", "state"):
        (s.PRIVATE / name).write_text(secrets.token_urlsafe(48))
    for name in ("edge", "issuer"):
        setup196.tls(s.PRIVATE, name, "127.0.0.1")
    Path("test.der").write_bytes(
        x509.load_pem_x509_certificate(
            (s.PRIVATE / "edge-ca.pem").read_bytes()
        ).public_bytes(serialization.Encoding.DER)
    )
    conf = (
        (s.HERE / "edge.conf")
        .read_text()
        .replace("@ROOT@", str(root))
        .replace("10.68.30.30", "127.0.0.1")
        .replace("10.68.30.107", "127.0.0.1")
        .replace("28443", "28543")
        .replace("28003", "28544")
    )
    check("10.68." not in conf and "listen 127.0.0.1:28543 ssl;" in conf)
    Path("edge.conf").write_text(conf)
    subprocess.run(
        [
            PG / "initdb",
            "-D",
            "data",
            "-U",
            "ot196_owner",
            "--auth-local=peer",
            "--auth-host=reject",
            "--locale=C",
            "-E",
            "UTF8",
        ],
        env=pg_env,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    Path("data/pg_ident.conf").write_text(
        "".join(
            f"test {pwd.getpwuid(os.getuid()).pw_name} ot196_{r}\n"
            for r in ("owner", "worker", "api")
        )
    )
    Path("data/pg_hba.conf").write_text("local all all peer map=test\n")
    stack.enter_context(
        child(
            [
                PG / "postgres16",
                "-D",
                str(root / "data"),
                "-p",
                "28446",
                "-h",
                "",
                "-k",
                str(root / "run"),
                "-c",
                "shared_buffers=16MB",
            ],
            pg_env,
            signal.SIGINT,
        )
    )
    for _ in range(80):
        if Path("run/.s.PGSQL.28446").exists():
            break
        time.sleep(0.05)
    time.sleep(0.2)
    s.provision()
    s.configure("api")
    from orchestrail_v2.api.app import app
    from orchestrail_v2.api import engine, lab
    from orchestrail_v2.persistence import models as m
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(
        create_engine(s.database("worker")),
        expire_on_commit=False,
        info={"pilot": None},
    )
    from unittest.mock import patch
    from orchestrail_v2.delivery.builtin_gitlab import BuiltinGitLabDeliveryService

    check(app.state.pilot is None)
    git = lab.git
    remote_attempts = []

    def local_only(path, *args):
        if args[0] in ("push", "pull", "clone", "fetch", "ls-remote") or (
            args[0] == "remote" and len(args) > 1
        ):
            remote_attempts.append(True)
            raise AssertionError
        return git(path, *args)

    stack.enter_context(patch.object(lab, "git", local_only))
    live_gitlab = stack.enter_context(
        patch.object(
            BuiltinGitLabDeliveryService, "__init__", side_effect=AssertionError
        )
    )
    demo = LocalDemo()
    native = eng.provider

    # After the three synthetic responses verify the actual unauthenticated failure path.
    def provider(deadline, valid):
        if len(demo.roles) >= 3:
            return native(deadline, valid)
        return demo.provider(deadline, valid)

    eng.provider = provider
    stack.enter_context(
        start(
            s.issuer_app(s.ORIGIN, s.ISSUER, s.PRIVATE, s.secret("client"), s.SUBJECT),
            host="127.0.0.1",
            port=28544,
            ssl_certfile="private/issuer.pem",
            ssl_keyfile="private/issuer.key",
            proxy_headers=False,
        )
    )
    stack.enter_context(
        start(
            s.protect(app, s.ORIGIN),
            uds=str(root / "run/api.sock"),
            forwarded_allow_ips="*",
        )
    )
    proxy = stack.enter_context(
        child(
            [
                "/opt/homebrew/bin/nginx",
                "-p",
                str(root) + "/",
                "-c",
                "edge.conf",
                "-e",
                "/dev/null",
            ],
            env,
        )
    )
    time.sleep(0.5)
    check(proxy.poll() is None)
    with subprocess.Popen(
        [str(HERE.parent / "browser")],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as browser:
        try:
            until = time.monotonic() + 125
            while browser.poll() is None and time.monotonic() < until:
                engine.tick(factory)
                time.sleep(0.4)
        finally:
            if browser.poll() is None:
                browser.kill()
            message = browser.communicate()[0].decode().strip()
            import re

            print(
                "browser",
                message if re.fullmatch("[A-Z0-9_]{1,40}", message) else "NO_RESULT",
                flush=True,
            )
    with factory() as db:
        usages = db.scalars(select(m.Usage).order_by(m.Usage.step_no)).all()
        blocked = [a for a in usages if a.status == "PAUSED"]
        check(
            len(blocked) == 1
            and blocked[0].error_code == "AI_PROVIDER_UNAVAILABLE"
            and blocked[0].cost_usd == 0
        )
        check(db.get(m.TaskRevisionRow, blocked[0].revision_id).fix_rounds_used == 0)
        print("unauthorized_blocked_no_cost_or_fix", True, flush=True)
        usages = [a for a in usages if a.status == "SUCCEEDED"]
        for a in usages:
            print(
                a.role_profile,
                a.status,
                a.error_code,
                a.input_tokens,
                a.output_tokens,
                a.duration_ms,
                str(a.cost_usd),
                a.cost_estimated,
                flush=True,
            )
        print("roles", demo.roles, "distinct_sessions", len(demo.sessions), flush=True)
        check(
            browser.returncode == 0
            and message == "PASSED"
            and demo.roles == ["ot-plan", "ot-code", "ot-review"]
        )
        check(
            len(usages) == 3
            and all(
                a.cost_estimated
                and a.status == "SUCCEEDED"
                and a.duration_ms > 0
                and (a.input_tokens, a.output_tokens) == (301, 16)
                and str(a.cost_usd) == "0.003490"
                and "sessionID" not in json.dumps(a.sanitized_trace_steps)
                for a in usages
            )
        )
        from orchestrail_v2.ai import ledger, port

        task = db.get(m.TaskRow, usages[0].task_id)
        project = db.get(m.ProjectRow, task.project_id)
        check(ledger.limit(ledger.budget(db, task, project, 1)) == port.SOFT)
        check(ledger.limit(ledger.budget(db, task, project, 3)) == port.HARD)
        check(
            all(
                a.model_id == eng.MODEL
                and all(
                    sid not in json.dumps(a.sanitized_trace_steps)
                    for sid in demo.sessions
                )
                for a in usages
            )
        )
        print("soft_hard_and_no_session_in_trace", True, flush=True)
        data = db.scalar(select(m.Execution)).data
        check(
            data["reports"][-1]["tested_commits_map"]
            == data["reviews"][-1]["reviewed_commits_map"]
            == data["commits"]
        )
        delivery = db.scalars(select(m.DeliveryRow)).one()
        check(
            delivery.mode == "SIMULATION"
            and delivery.real_remote_writes == 0
            and not delivery.can_enter_acceptance
            and not db.scalar(
                select(m.DecisionRow.id).where(
                    m.DecisionRow.decision_type.in_(
                        (
                            "ACCEPTANCE_DECIDE",
                            "OWNER_ACCEPTANCE",
                            "DELIVERY_CONFIRM_REAL",
                        )
                    )
                )
            )
        )
        repos = db.scalars(select(m.DeliveryRepoRow)).all()
        check(len(repos) == 2 and {row.repo_key for row in repos} == set(lab.FILES))
        for row in repos:
            tree = lab.tree(delivery.run_id, row.repo_key)
            check(
                row.delivery_id == delivery.id
                and row.repo_status == "SIMULATED"
                and row.merge_state == "SIMULATED_NO_MR"
                and not (row.mr_ref or row.mr_url or row.verified_mr_ref)
                and row.tested_commit
                == data["commits"][row.repo_key]
                == lab.git(tree, "rev-parse", "HEAD")
                and row.target_head == lab.git(tree, "rev-parse", "main")
                and not lab.git(tree, "remote")
                and not lab.git(tree, "branch", "--list", "simulation")
            )
            attempts = db.scalars(
                select(m.DeliveryAttemptRow).filter_by(delivery_repo_id=row.id)
            ).all()
            check(
                len(attempts) == 2
                and {a.effect_type for a in attempts} == {"PUSH", "MR"}
            )
            for attempt in attempts:
                observation = db.scalars(
                    select(m.DeliveryObservationRow).filter_by(attempt_id=attempt.id)
                ).one()
                check(
                    attempt.attempt_status == "SIMULATED"
                    and observation.remote_ref == "SIMULATION"
                    and observation.merge_state == "SIMULATED_NO_MR"
                )
        check(not remote_attempts and not live_gitlab.called)
        print(
            "preview_before_after_simulation_match",
            True,
            "actual_acceptance",
            False,
            flush=True,
        )
        print(
            "repos",
            len(repos),
            "real_remote_writes",
            delivery.real_remote_writes,
            "git_remote_attempts",
            len(remote_attempts),
            "live_clients",
            live_gitlab.call_count,
            flush=True,
        )
    factory.kw["bind"].dispose()


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        check(HERE.parent == Path("/private/tmp/ot196-e2e"))
        with (
            tempfile.TemporaryDirectory(
                dir="/private/tmp", prefix="ot196-synthetic-"
            ) as temp,
            ExitStack() as stack,
        ):
            exercise(Path(temp), stack)
        os.chdir(HERE)
        cancellation()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-6:]
            ],
        )
        raise SystemExit(1)
