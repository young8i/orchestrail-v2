"""A temporary PG16 data directory and a real private UDS. S3 is a loopback protocol fixture."""

import base64
from contextlib import contextmanager
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
from threading import Thread
import time
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from orchestrail_v2.api import evidence, lab
from orchestrail_v2.api.app import create_app
from orchestrail_v2.infra import review, storage
from orchestrail_v2.persistence import models as m
from test_mn01_delivery import session
from test_mn01_fullstack import ACCESS, private

HOST = "access.invalid"
ORIGIN = "https://" + HOST


@pytest.fixture
def home(monkeypatch):
    monkeypatch.syspath_prepend(str(ACCESS))
    import service
    import injection

    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp).resolve()
        injection.initialize(root)
        monkeypatch.setattr(service, "ROOT", root)
        monkeypatch.setattr(service, "PRIVATE", root / "private")
        with patch.dict(
            os.environ,
            {
                "PATH": os.environ["PATH"],
                "HOME": str(root),
                "LANG": "en_US.UTF-8",
                "ORCHESTRAIL_REVIEW_SOCKET": str(root / "run/review.sock"),
            },
            clear=True,
        ):
            yield service


def device(directory, name):
    key = ec.generate_private_key(ec.SECP256R1())
    private(
        directory / name,
        key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        ),
    )
    return key


def test_only_enrolled_proof_assigns_role(home):
    from device import Device, registered

    developer = device(home.PRIVATE, "device.pub")
    reviewer = device(home.PRIVATE, "infra/identities/security196.pub")
    approval = Device(home.PRIVATE, ORIGIN)
    challenge = secrets.token_bytes()
    owner = (home.SUBJECT, "DEVELOPER")
    for key, expected in [(developer, owner), (reviewer, ("security196", "INDEPENDENT_SECURITY"))]:
        proof = key.sign(challenge, ec.ECDSA(hashes.SHA256()))
        assert approval.principal(challenge, proof, owner) == expected
    private(
        home.PRIVATE / "infra/identities/ops196.pub",
        (home.PRIVATE / "infra/identities/security196.pub").read_bytes(),
    )
    with pytest.raises(ValueError):
        registered(home.PRIVATE)
    private(
        home.PRIVATE / "device.pub",
        (home.PRIVATE / "infra/identities/security196.pub").read_bytes(),
    )
    with pytest.raises(ValueError):
        approval.principal(challenge, proof, owner)


def test_listener_rejects_confused_identity_and_unsafe_sockets(home):
    os.environ.update(
        ORCHESTRAIL_STORAGE_ROLE="review",
        QUARANTINE_ACCESS_KEY=secrets.token_hex(),
        QUARANTINE_SECRET_KEY=secrets.token_hex(),
    )
    path = home.ROOT / "run/review.sock"
    for key in ("CLEAN_SECRET_KEY", "MINIO_ROOT_USER"):
        with patch.dict(os.environ, {key: ""}), pytest.raises(ValueError), review.listener():
            pytest.fail("credential mixing")
    with patch.dict(os.environ, ORCHESTRAIL_STORAGE_ROLE="other"), pytest.raises(ValueError):
        storage.client()
    path.write_bytes(b"occupied")
    with pytest.raises(ValueError), review.listener():
        pytest.fail("ordinary file cannot be replaced")
    assert path.read_bytes() == b"occupied"
    path.unlink()
    with review.listener():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        with pytest.raises(RuntimeError), review.listener():
            pytest.fail("active listener cannot be stolen")
        path.chmod(0o660)
        with pytest.raises(ValueError):
            storage.socket_path()
    assert not path.exists()
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind(str(path))
        path.chmod(0o600)
    with review.listener():
        assert path.is_socket()
    assert not path.exists()


@contextmanager
def provision(home):
    root = home.ROOT
    data = str(root / "data")
    subprocess.run(
        ["initdb", "-D", data, "-U", "ot196_owner", "--locale=C", "-E", "UTF8", "-A", "trust"],
        check=True,
        capture_output=True,
    )
    ctl = ["pg_ctl", "-D", data, "-w"]
    subprocess.run(
        [
            *ctl,
            "-o",
            f"-h '' -k {root}/run -p 28446 -c unix_socket_permissions=0700",
            "-l",
            str(root / "pg.log"),
            "start",
        ],
        check=True,
        capture_output=True,
    )
    try:
        home.provision()
        engine = create_engine(home.database("api"))
        try:
            yield sessionmaker(engine, expire_on_commit=False)
        finally:
            engine.dispose()
    finally:
        subprocess.run([*ctl, "stop", "-m", "fast"], check=True, capture_output=True)


@contextmanager
def buckets():
    objects = {}
    checks = []
    faults = {}
    ids = {name: secrets.token_hex(12) for name in ("clean", "quarantine")}

    class S3(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def serve(self):
            header = self.headers["Authorization"]
            name = next(k for k, v in ids.items() if "Credential=" + v + "/" in header)
            own = "/evidence-" + name
            status = 200
            result = b""
            if not (self.path == own or self.path.startswith(own + "/")):
                assert self.command == "HEAD" and self.path.endswith("orchestrail-permission-check")
                status = faults.get(name, 403)
                checks.append((name, status))
            elif self.command == "PUT":
                objects[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("ETag", '"fixture"')
                self.end_headers()
                return
            elif self.command == "GET":
                result = objects[self.path]
            elif self.command == "DELETE":
                objects.pop(self.path, None)
                status = 204
            self.send_response(status)
            self.send_header("Content-Length", str(len(result)))
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            if result:
                self.wfile.write(result)

        do_GET = do_HEAD = do_PUT = do_DELETE = serve

    with ThreadingHTTPServer(("127.0.0.1", 0), S3) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield (f"127.0.0.1:{server.server_port}", ids, checks, faults, objects)
        finally:
            server.shutdown()
            thread.join(timeout=3)


@contextmanager
def process(home, endpoint, ids):
    env = dict(
        PATH=os.environ["PATH"],
        HOME=str(home.ROOT),
        ORCHESTRAIL_STORAGE_ROLE="review",
        ORCHESTRAIL_DATABASE_URL=home.database("review"),
        ORCHESTRAIL_MINIO=endpoint,
        ORCHESTRAIL_MINIO_TLS="false",
        ORCHESTRAIL_REVIEW_SOCKET=os.environ["ORCHESTRAIL_REVIEW_SOCKET"],
        QUARANTINE_ACCESS_KEY=ids["quarantine"],
        QUARANTINE_SECRET_KEY=secrets.token_hex(),
    )
    code = "from orchestrail_v2.infra.review import serve; serve('https://access.invalid')"
    p = subprocess.Popen(
        [sys.executable, "-IB", "-c", code],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        path = Path(env["ORCHESTRAIL_REVIEW_SOCKET"])
        for _ in range(200):
            assert p.poll() is None
            if path.is_socket():
                break
            time.sleep(0.05)
        assert storage.socket_path() == path
        with httpx.Client(
            transport=httpx.HTTPTransport(uds=str(path)),
            trust_env=False,
            base_url="http://" + HOST,
            headers={"X-Forwarded-Proto": "https"},
        ) as c:
            yield c
    finally:
        if p.poll() is None:
            p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise


def sample(factory, raw, clean):
    task, rev, run = (uuid4().hex for _ in range(3))
    with factory.begin() as db:
        db.add(
            m.TaskRow(
                id=task,
                org_id="demo-196",
                project_id="mall-core",
                owner_user_id="developer196",
                owner_name="developer",
                title="test",
                external_source="",
                current_revision_id=rev,
                stage_label="EVIDENCE_INCOMPLETE",
            )
        )
        db.flush()
        db.add(
            m.TaskRevisionRow(
                id=rev,
                task_id=task,
                revision_no=1,
                goal="test",
                delivery_mode="SIMULATION",
                pinned_policy_release_id="fixture",
            )
        )
        db.flush()
        db.add(
            m.TaskRunRow(
                id=run,
                task_id=task,
                revision_id=rev,
                run_no=1,
                node_id="test",
                status="RUNNING",
                summary="test",
            )
        )
        db.flush()
        keys = []
        for body, bucket, status in (
            (raw, storage.RESTRICTED, "QUARANTINED"),
            (clean, storage.CLEAN, "CLEAN"),
        ):
            key = uuid4().hex
            lab.blob(bucket, key, body)
            keys.append(key)
            db.add(
                m.ArtifactRow(
                    id=key,
                    object_key=key,
                    org_id="demo-196",
                    task_id=task,
                    revision_id=rev,
                    run_id=run,
                    kind="TRACE",
                    title="sample",
                    step_id="test:1",
                    storage_bucket=bucket,
                    sha256=lab.digest(body),
                    tested_commits_hash="fixture",
                    sanitization_status=status,
                    user_access_until=m.utcnow() + timedelta(hours=1),
                    summary="test",
                )
            )
        return keys


def test_pg_review_uds_and_physical_identity_boundary(home):
    for user in ("security196", "ops196", "audit196"):
        device(home.PRIVATE, "infra/identities/" + user + ".pub")
    with provision(home) as factory, buckets() as (endpoint, ids, checks, faults, objects):
        os.environ.update(
            ORCHESTRAIL_MINIO=endpoint,
            ORCHESTRAIL_MINIO_TLS="false",
            ORCHESTRAIL_STORAGE_ROLE="normal",
            CLEAN_ACCESS_KEY=ids["clean"],
            CLEAN_SECRET_KEY=secrets.token_hex(),
            ORCHESTRAIL_EXECUTION="true",
            ORCHESTRAIL_OIDC_STATE_SECRET=secrets.token_hex(),
        )
        raw = b"restricted-" + base64.b64encode(secrets.token_bytes())
        clean = b"clean copy"
        os.environ["ORCHESTRAIL_PUBLIC_ORIGIN"] = ORIGIN
        app = create_app(home.database("api"), env="production", oidc=object())
        with (
            process(home, endpoint, ids) as review_client,
            TestClient(
                home.protect(app, ORIGIN), base_url=ORIGIN, headers={"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
            ) as api,
        ):
            assert storage.check() and checks == [("clean", 403), ("quarantine", 403)]
            for role in ids:
                for status in (200, 404):
                    faults[role] = status
                    try:
                        assert not storage.check()
                    except httpx.HTTPStatusError as exc:
                        assert role == "quarantine" and exc.response.status_code == 503
                faults.clear()
            key, copy = sample(factory, raw, clean)
            assert (
                objects["/evidence-quarantine/" + key] == raw
                and objects["/evidence-clean/" + copy] == clean
            )
            with pytest.raises(RuntimeError):
                lab.blob(storage.RESTRICTED, key)
            url = "/v2/quarantine/" + key
            owner = {"cookie": session(factory, "developer196")}
            security = {"cookie": session(factory, "security196")}
            ops = {"cookie": session(factory, "ops196")}
            assert review_client.get(url).status_code == 401
            assert (
                review_client.get(url, headers=owner).json()["error"]["code"]
                == "QUARANTINE_OWNER_FORBIDDEN"
            )
            assert review_client.get(url, headers=ops).json()["error"]["code"] == "ROLE_FORBIDDEN"
            for bad in (
                {"X-Actor-Id": "security196"},
                {"Origin": "https://evil.invalid"},
                {"host": "other.invalid"},
                {"sec-fetch-site": "same-site"},
            ):
                assert review_client.get(url, headers=security | bad).status_code == 403
            assert review_client.get("/check", headers=security).status_code == 403
            assert (
                review_client.put("/ingest/" + key, headers=security, content=clean).status_code
                == 403
            )
            assert review_client.get(url + "?copy=true", headers=security).status_code == 403
            assert api.get(url, headers=security).status_code == 403
            assert api.get(url + "?copy=true", headers=security).content == clean
            assert not any(
                raw in res.content
                for res in (
                    api.get("/v2/quarantine", headers=security),
                    api.get(url, headers=owner),
                    api.get("/v2/evidence/" + key, headers=owner),
                )
            )
            result = review_client.get(url, headers=security)
            assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
            assert result.json()["restricted_preview_text"] == raw.decode()
            assert "evidence-quarantine" not in result.text
            payload = dict(
                replacement_artifact_id=copy,
                step_id="test:1",
                tested_commits_hash="fixture",
                passed=True,
                review_note="checked",
            )

            def verify(user):
                return api.post(
                    url + "/verify-copy",
                    json=payload,
                    headers=user | {"Idempotency-Key": uuid4().hex},
                )

            assert verify(owner).json()["error"]["code"] == "QUARANTINE_OWNER_FORBIDDEN"
            assert verify(ops).json()["error"]["code"] == "ROLE_FORBIDDEN"
            assert verify(security).json()["verified"]
            assert review_client.get(url, headers=security).status_code == 404
            with factory.begin() as db:
                evidence.purge_replaced(db)
            assert "/evidence-quarantine/" + key not in objects
            with factory.begin() as db:
                audit = list(db.scalars(select(m.AuditRow)))
                assert {a.action for a in audit} == {
                    "quarantine-read",
                    "quarantine-copy-read",
                    "verify-copy",
                    "quarantine-purged",
                }
                records = str([a.record for a in audit])
                assert raw.decode() not in records and ids["clean"] not in records
                assert db.get(m.ArtifactRow, key).object_key is None
        assert not (home.ROOT / "run/review.sock").exists()
        for role, statement in (
            ("review", "UPDATE artifacts SET id=id"),
            ("review", "DELETE FROM control_audit"),
            ("review", "SELECT * FROM executions"),
            ("worker", "SELECT * FROM sessions"),
            ("api", "DELETE FROM project_roles"),
        ):
            engine = create_engine(home.database(role))
            try:
                with pytest.raises(DBAPIError), engine.begin() as conn:
                    conn.execute(text(statement))
            finally:
                engine.dispose()
