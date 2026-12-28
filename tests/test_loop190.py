"""Fresh synthetic P-256 keys and an actual TLS issuer. No pilot registrations."""

from contextlib import contextmanager
import base64
from pathlib import Path
import secrets
import ssl
import tempfile
import threading
import time
from types import SimpleNamespace
from urllib.parse import urlsplit, parse_qs

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select
import uvicorn
from orchestrail_v2.api import lab, auth
from orchestrail_v2.infra import review190, identity
from orchestrail_v2.persistence import models as m
from test_wave2 import Run, api as fixture, isolated as isolated

api = fixture


@contextmanager
def server(app, **options):
    config = uvicorn.Config(
        app,
        access_log=False,
        log_config=None,
        log_level="critical",
        proxy_headers=False,
        ws="none",
        **options,
    )
    sock = config.bind_socket()
    instance = uvicorn.Server(config)
    thread = threading.Thread(
        target=instance.run, kwargs={"sockets": [sock]}, daemon=True
    )
    thread.start()
    try:
        for _ in range(200):
            if instance.started:
                break
            time.sleep(0.01)
        assert instance.started
        yield
    finally:
        instance.should_exit = True
        thread.join(5)
        sock.close()
        assert not thread.is_alive()


def device():
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return key, public.hex()


@pytest.fixture(autouse=True)
def clean_start(monkeypatch):
    from orchestrail_v2.api import app
    from orchestrail_v2.persistence.seed import seed_v2_1_demo_data

    monkeypatch.setattr(
        app,
        "seed_v2_1_demo_data",
        lambda db: seed_v2_1_demo_data(db, projects_only=True),
    )


def test_tls_review(api, monkeypatch, capsys):
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "deploy/mn01")
    )
    import loop190
    import portal190
    import provision

    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp).resolve()
        monkeypatch.setattr(portal190, "ROOT", root)
        tls = root / "issuer-review-private"
        tls.mkdir(mode=0o700)
        monkeypatch.setattr(provision, "PRIVATE", tls)
        provision.certificates("offline synthetic TLS")
        issuer, client, callback, role = loop190.settings("review")
        key, point = device()
        other, owner = device()
        subject = client + "-" + secrets.token_hex(16)
        secret = secrets.token_urlsafe(32)
        for k, v in dict(
            ISSUER_ENABLE="approved",
            SUBJECT=subject,
            ORG="org-1",
            DEVICE_PUBLIC=point,
            OWNER_PUBLIC=owner,
            OWNER_UID="501",
            CONSOLE_UID="502",
            CLIENT_SECRET=secret,
        ).items():
            monkeypatch.setenv("OT190_" + k, v)
        for k, v in dict(
            ISSUER=issuer,
            CLIENT_ID=client,
            CLIENT_SECRET=secret,
            CALLBACK_URL=callback,
            CA_BUNDLE=str(tls / "ca.pem"),
            STATE_SECRET=secrets.token_urlsafe(32),
        ).items():
            monkeypatch.setenv("ORCHESTRAIL_OIDC_" + k, v)
        for field, value in [("CONSOLE_UID", "501"), ("OWNER_PUBLIC", point)]:
            with monkeypatch.context() as mp:
                mp.setenv("OT190_" + field, value)
                with pytest.raises(ValueError):
                    loop190.configured("review")
        with api.app.state.session_factory() as db:
            assert not db.scalar(select(m.TaskRow.id))
        run = Run(api)
        marker = "OT190-SYNTH-" + secrets.token_hex(16) + "12345678"
        monkeypatch.setattr(lab, "probe", lambda url: (True, marker.encode(), b"clean"))
        run.tick(2)
        task = run.path.split("/")[-1]
        with run.factory.begin() as db:
            db.get(m.TaskRow, task).title = "mn01 G3 190-2471"
            sample = db.scalar(
                select(m.ArtifactRow.id).filter_by(
                    run_id=run.id, sanitization_status="QUARANTINED"
                )
            )
        private = root / "review-190-private"
        private.mkdir(mode=0o700)
        service = SimpleNamespace(
            state=SimpleNamespace(session_factory=run.factory, sandbox=False)
        )
        restricted = review190.scoped(service, task, sample, "security")
        monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "false")
        gateway = portal190.portal((task, sample, "security", run.factory))
        with (
            server(restricted, uds=str(private / "review.sock")),
            server(
                loop190.configured("review"),
                host="127.0.0.1",
                port=19448,
                ssl_certfile=str(tls / "tls.pem"),
                ssl_keyfile=str(tls / "tls.key"),
            ),
            TestClient(gateway, base_url=portal190.ORIGIN, follow_redirects=False) as c,
            httpx.Client(
                base_url=issuer,
                verify=ssl.create_default_context(cafile=tls / "ca.pem"),
                trust_env=False,
            ) as browser,
        ):
            meta = browser.get("/.well-known/openid-configuration").json()
            assert identity.validate(meta)
            for name in (
                "issuer",
                "token_endpoint",
                "authorization_endpoint",
                "jwks_uri",
            ):
                with pytest.raises(ValueError):
                    identity.validate(meta | {name: "https://127.0.0.1:19445"})

            def login(wrong_state=False):
                response = c.get(portal190.LOGIN)
                url = response.headers["location"]
                assert url.startswith(issuer + "/authorize?")
                args = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
                for change in (
                    dict(redirect_uri=loop190.settings("owner")[2]),
                    dict(client_id="ot190-owner"),
                    dict(code_challenge_method="plain"),
                ):
                    assert (
                        browser.get("/authorize", params=args | change).status_code
                        == 400
                    )
                page = browser.get(url)
                path = page.text.split('href="')[1].split('"')[0]

                def sign(k):
                    proof = k.sign(
                        path.split("/")[-1].encode(), ec.ECDSA(hashes.SHA256())
                    )
                    return browser.post(
                        path,
                        headers={"X-Mn01-Presence": base64.b64encode(proof).decode()},
                    )

                assert sign(other).status_code == 403
                redirect = sign(key)
                assert redirect.status_code == 303 and sign(key).status_code == 400
                location = redirect.headers["location"]
                assert location.startswith(callback + "?")
                if wrong_state:
                    return c.get(
                        portal190.RETURN,
                        params={
                            "state": secrets.token_urlsafe(),
                            "code": secrets.token_urlsafe(),
                        },
                    )
                return c.get(location)

            assert "STATE_MISMATCH" in login(True).headers["location"]
            assert "FAILED" in login().headers["location"]
            for who in ("wang", "audit", "security"):
                with run.factory.begin() as db:
                    u = db.get(m.UserRow, who)
                    if who == "audit":
                        db.delete(
                            db.get(m.ProjectRoleRow, ("audit", "mall-core", "AUDITOR"))
                        )
                        db.add(
                            m.ProjectRoleRow(
                                user_id=who,
                                project_id="mall-core",
                                role="INDEPENDENT_SECURITY",
                            )
                        )
                    u.oidc_subject = subject
                    u.oidc_issuer = issuer
                result = login()
                if who != "security":
                    assert (
                        "FAILED" in result.headers["location"]
                        and auth.COOKIE not in c.cookies
                    )
                    with run.factory.begin() as db:
                        db.get(m.UserRow, who).oidc_subject = None
            assert result.headers["location"] == "/" and auth.COOKIE in c.cookies
            headers = {"sec-fetch-site": "same-origin"}
            for path in (
                "/v2/review?copy=true",
                "/v2/quarantine/" + sample,
                "/v2/review/other",
            ):
                assert c.get(path, headers=headers).status_code == 403
            result = c.get("/v2/review", headers=headers)
            assert (
                result.status_code == 200
                and result.headers["cache-control"] == "no-store"
            )
            assert result.json()["restricted_preview_text"] == marker
            with run.factory.begin() as db:
                logs = db.scalars(
                    select(m.AuditRow).filter_by(task_id=task, action="quarantine-read")
                ).all()
                assert (
                    len(logs) == 1
                    and logs[0].actor_id == "security"
                    and logs[0].record == {"artifact_id": sample}
                )
                db.add(
                    m.ProjectRoleRow(
                        user_id="security", project_id="mall-core", role="DEVELOPER"
                    )
                )
            assert c.get("/v2/review", headers=headers).status_code == 403
        output = capsys.readouterr()
        assert all(
            s not in output.out + output.err
            for s in [marker, subject, secret, sample, task]
        )


def test_offline_owner_profile(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "deploy/mn01")
    )
    import loop190
    import provision

    issuer, client, callback, role = loop190.settings("owner")
    assert (issuer, client, callback, role) == (
        "https://127.0.0.1:19449",
        "ot190-owner",
        "https://127.0.0.1:19447/v2/auth/oidc/callback",
        "DEVELOPER",
    )
    tls = tmp_path / "issuer-owner-private"
    tls.mkdir(mode=0o700)
    monkeypatch.setattr(provision, "PRIVATE", tls)
    provision.certificates("offline owner")
    for k, v in dict(
        ISSUER=issuer,
        CLIENT_ID=client,
        CLIENT_SECRET=secrets.token_urlsafe(32),
        CALLBACK_URL=callback,
        CA_BUNDLE=str(tls / "ca.pem"),
        STATE_SECRET=secrets.token_urlsafe(32),
    ).items():
        monkeypatch.setenv("ORCHESTRAIL_OIDC_" + k, v)
    identity.loopback190("owner", tmp_path)
    for field, value in (
        ("CALLBACK_URL", loop190.settings("review")[2]),
        ("CLIENT_ID", "ot190-review"),
        ("ISSUER", "https://127.0.0.1:19445"),
    ):
        with monkeypatch.context() as mp:
            mp.setenv("ORCHESTRAIL_OIDC_" + field, value)
            with pytest.raises(ValueError):
                identity.loopback190("owner", tmp_path)
    with TestClient(loop190.locked(), base_url=issuer) as c:
        for path in ("/authorize", "/keys", "/.well-known/openid-configuration"):
            assert c.get(path).status_code == 403
