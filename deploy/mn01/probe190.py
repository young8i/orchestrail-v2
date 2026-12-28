"""mn01 disposable PG only. No connections to pilot database, GitLab, IdP or S3."""

import os
import re
import secrets
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from time import sleep
from uuid import uuid4
from sqlalchemy import create_engine, text
from orchestrail_v2.infra.runtime import docker

IMAGE = "postgres:16@sha256:3adddbb168971a92f5e43d7ad6e2f9e3d0e3586788993eae967c653844628537"


ROOT = Path(__file__).resolve().parents[2]
MARKER = ROOT / "bootstrap-private/database"
PGDATA = "/var/lib/postgresql/data/cluster"


def owned(label):
    return (
        label in docker("volume", "ls", "-q", "--filter", "label=" + label).splitlines()
    )


def stop(label):
    for item in docker(
        "ps", "-aq", "--no-trunc", "--filter", "label=" + label
    ).splitlines():
        if docker("inspect", "--format", "{{.Name}}", item) != "/" + label:
            raise ValueError()
        docker("stop", "-t", "3", item)
    for item in docker(
        "network", "ls", "--no-trunc", "-q", "--filter", "label=" + label
    ).splitlines():
        docker("network", "rm", item)
    assert not docker("ps", "-aq", "--filter", "label=" + label)
    assert not docker("network", "ls", "-q", "--filter", "label=" + label)
    print("cleanup verified", label)


def probe(action):
    assert not any(
        k.startswith(("ORCHESTRAIL_", "PG", "CLEAN_", "QUARANTINE_"))
        for k in os.environ
    )
    fresh = action in ("probe", "prepare")
    if fresh:
        if MARKER.exists():
            raise ValueError("already prepared")
        label = "g3-190-" + uuid4().hex
        assert docker("volume", "create", "--label", label, label) == label
    else:
        label = MARKER.read_text()
        assert re.fullmatch("g3-190-[a-f0-9]{32}", label) and owned(label)
        if action == "stop":
            return stop(label)
        assert not docker("ps", "-aq", "--filter", "label=" + label)
        assert not docker("network", "ls", "-q", "--filter", "label=" + label)
    running = False
    try:
        net = docker("network", "create", "--label", label, label)
        init = (
            """umask 077
          for i in $(seq 100); do [ -f /tmp/start ] && break; sleep .1; done
          initdb -D "$PGDATA" -U postgres --auth-host=scram-sha-256 --auth-local=peer --pwfile=/tmp/start
          echo "host postgres,ot190_2471_receipt postgres samenet scram-sha-256" >> "$PGDATA/pg_hba.conf"
          echo "host ot190_2471_receipt ot190_api,ot190_worker,ot190_review,ot190_audit samenet scram-sha-256" >> "$PGDATA/pg_hba.conf"
          rm /tmp/start
          """
            if fresh
            else 'test -f "$PGDATA/PG_VERSION"; '
        )
        container = docker(
            "run",
            "--detach",
            "--rm",
            "--pull=never",
            "--name",
            label,
            "--label",
            label,
            "--network",
            net,
            "--user",
            "postgres",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--memory",
            "320m",
            "--pids-limit",
            "64",
            "--read-only",
            "--log-driver",
            "none",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=144m,mode=1777",
            "--mount",
            "type=volume,source=" + label + ",target=/var/lib/postgresql/data",
            "--env",
            "PGDATA=" + PGDATA,
            "-p",
            "127.0.0.1:15433:5432",
            "--entrypoint",
            "sh",
            IMAGE,
            "-ec",
            init
            + """exec postgres -D "$PGDATA" -h '*' -k /tmp -c shared_buffers=16MB -c max_connections=24""",
        )
        if not fresh:
            for _ in range(40):
                try:
                    docker(
                        "exec",
                        container,
                        "pg_isready",
                        "-h",
                        "/tmp",
                        "-d",
                        "ot190_2471_receipt",
                    )
                    running = True
                    print("isolated PG ready", label)
                    return
                except RuntimeError:
                    sleep(0.25)
            raise RuntimeError()
        pw = secrets.token_hex(32)
        docker(
            "exec",
            "-i",
            container,
            "sh",
            "-ec",
            "umask 077; cat >/tmp/in; mv /tmp/in /tmp/start",
            data=(pw + "\n").encode(),
        )
        endpoint = docker("port", container, "5432/tcp")
        assert endpoint == "127.0.0.1:15433"
        url = f"postgresql+psycopg://postgres:{pw}@{endpoint}/postgres"
        for _ in range(40):
            try:
                docker(
                    "exec",
                    container,
                    "pg_isready",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "postgres",
                    "-d",
                    "postgres",
                )
                break
            except RuntimeError:
                sleep(0.25)
        else:
            raise RuntimeError("PG not ready")
        admin = create_engine(url, isolation_level="AUTOCOMMIT")
        with admin.connect() as con:
            con.exec_driver_sql("CREATE DATABASE ot190_2471_receipt")
        admin.dispose()
        url = url.rsplit("/", 1)[0] + "/ot190_2471_receipt"
        node = "g3-190-2471-receipt"
        env = dict(
            os.environ,
            ORCHESTRAIL_ENV="production",
            ORCHESTRAIL_NODE=node,
            ORCHESTRAIL_TEMPORAL_TASK_QUEUE=node,
            ORCHESTRAIL_DATABASE_URL=url,
            ORCHESTRAIL_LAB=str(Path.cwd() / "isolated-190" / node),
        )
        engine = create_engine(url)
        with ExitStack() as stack:
            stack.callback(engine.dispose)
            with engine.connect() as db:
                version = db.scalar(text("show server_version_num"))
                assert version == "160016"
            print(label, version, flush=True)
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                env=env,
                cwd=ROOT,
                timeout=45,
                check=True,
                capture_output=True,
            )
            os.environ.update(
                {
                    k: v
                    for k, v in env.items()
                    if k.startswith("ORCHESTRAIL_") and k != "ORCHESTRAIL_DATABASE_URL"
                }
            )
            from orchestrail_v2.api.app import create_app
            from orchestrail_v2.api import drill190, engine as runner
            from orchestrail_v2.persistence import models as m
            from sqlalchemy import select, func
            from fastapi import HTTPException
            from bootstrap190 import eligible

            app = create_app(url, env="production", allow_sandbox_auth=False)
            factory = app.state.session_factory
            assert not app.state.sandbox and app.state.pilot is None
            assert drill190.endpoint(app.state.engine.url, node)
            assert runner.NODE == node and drill190.submitted(factory, node) is None
            try:
                runner.pending(factory)
            except HTTPException:
                pass
            else:
                raise RuntimeError("unbound worker")
            with factory() as db:
                assert not eligible(db, None)
                assert (
                    db.scalar(text("select current_database()")) == "ot190_2471_receipt"
                )
                print(
                    "revision",
                    db.scalar(text("select version_num from alembic_version")),
                )
                counts = {
                    model.__tablename__: db.scalar(
                        select(func.count()).select_from(model)
                    )
                    for model in (
                        m.TaskRow,
                        m.TaskRunRow,
                        m.ProjectRow,
                        m.UserRow,
                        m.ProjectRoleRow,
                        m.OutboxRow,
                        m.Node,
                        m.ArtifactRow,
                        m.DeliveryAttemptRow,
                    )
                }
                print(counts, flush=True)
                assert not any(counts.values())
            print("production, missing binding denied, unbound worker denied", node)
            app.state.engine.dispose()
        if action == "prepare":
            with MARKER.open("x") as fp:
                fp.write(label)
    finally:
        if not running:
            stop(label)
            if fresh and not MARKER.exists() and owned(label):
                docker("volume", "rm", label)
                assert not owned(label)
                print("temporary volume removed")


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if (
        not __debug__
        or len(sys.argv) != 2
        or sys.argv[1] not in ("probe", "prepare", "start", "stop")
    ):
        raise SystemExit(1)
    try:
        os.umask(0o077)
        probe(sys.argv[1])
    except Exception as exc:
        import traceback

        print(
            "failed",
            type(exc).__name__,
            [
                x.lineno
                for x in traceback.extract_tb(exc.__traceback__)
                if x.filename == __file__
            ],
        )
        raise SystemExit(1)
