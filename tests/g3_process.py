"""mn01 disposable PG only. No connections to pilot database, GitLab, IdP or S3."""

import os
import secrets
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from time import sleep
from uuid import uuid4
from sqlalchemy import create_engine, text
from orchestrail_v2.infra.runtime import docker
from test_g3_sse import test_new_task_revoke as revoke
from test_wave0_postgres import server

IMAGE = "postgres:16@sha256:3adddbb168971a92f5e43d7ad6e2f9e3d0e3586788993eae967c653844628537"


def test_disposable():
    assert not any(
        k.startswith(("ORCHESTRAIL_", "PG", "CLEAN_", "QUARANTINE_"))
        for k in os.environ
    )
    label = "g3-190-" + uuid4().hex
    net = docker("network", "create", "--label", label, label)
    container = None
    try:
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
            "--tmpfs",
            "/var/lib/postgresql/data:rw,noexec,nosuid,size=1m,mode=1777",
            "-p",
            "127.0.0.1::5432",
            "--entrypoint",
            "sh",
            IMAGE,
            "-ec",
            """umask 077
          for i in $(seq 100); do [ -f /tmp/start ] && break; sleep .1; done
          initdb -D /tmp/db -U g3 --auth-host=scram-sha-256 --auth-local=peer --pwfile=/tmp/start
          echo "host postgres g3 samenet scram-sha-256" >> /tmp/db/pg_hba.conf
          rm /tmp/start
          exec postgres -D /tmp/db -h '*' -k /tmp -c shared_buffers=16MB -c max_connections=24""",
        )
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
        assert endpoint.startswith("127.0.0.1:") and endpoint.split(":")[1].isdigit()
        url = f"postgresql+psycopg://g3:{pw}@{endpoint}/postgres"
        env = dict(
            os.environ,
            ORCHESTRAIL_ENV="test",
            ORCHESTRAIL_ALLOW_SANDBOX_AUTH="true",
            ORCHESTRAIL_DATABASE_URL=url,
            ORCHESTRAIL_EXECUTION="true",
        )
        for _ in range(40):
            try:
                docker(
                    "exec",
                    container,
                    "pg_isready",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "g3",
                    "-d",
                    "postgres",
                )
                break
            except RuntimeError:
                sleep(0.25)
        else:
            raise RuntimeError("PG not ready")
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
                cwd=Path(__file__).resolve().parents[1],
                timeout=45,
                check=True,
                capture_output=True,
            )
            revoke(
                (
                    engine,
                    stack.enter_context(server(env)),
                    stack.enter_context(server(env)),
                )
            )
    finally:
        try:
            if (
                container
                and container
                in docker(
                    "ps", "-aq", "--no-trunc", "--filter", "label=" + label
                ).splitlines()
            ):
                docker("rm", "-f", container)
        finally:
            docker("network", "rm", net)
        assert not docker("ps", "-aq", "--filter", "label=" + label)
        assert not docker("network", "ls", "-q", "--filter", "label=" + label)
        print("cleanup verified", label)
