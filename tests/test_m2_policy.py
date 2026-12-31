"""Process templates, credential boundaries, device identity and checked multi-repo proposals."""

import json
import os
import plistlib
import secrets
from types import SimpleNamespace

import pytest

from orchestrail_v2.ai import port
from orchestrail_v2.ai.drivers import engineer, live
from orchestrail_v2.node import auth
from orchestrail_v2.workspace import changes, registry
from test_m2_runtime import ORG, answers, enroll
from test_mn01_fullstack import ACCESS, private
from test_mn01_review import device, home as installation

home = installation


def prepared(home):
    import m2

    assert m2.prepare(
        home.ROOT, answers("new-node", ORG, secrets.token_hex(), "ISOLATED")
    )
    return home.PRIVATE / "infra/m2"


def test_device_rebinding_is_never_an_alias(home):
    import m2_registry

    demo = device(home.PRIVATE, "device.pub")
    security = device(home.PRIVATE, "infra/identities/security196.pub")
    actor = enroll(home, "worker-a", "DEVELOPER")
    for key in [demo, security, actor]:
        with pytest.raises(ValueError):
            enroll(home, "worker-b", "DEVELOPER", key=key)
    for subject in (
        "subject-worker-a",
        "device-196",
        "developer196",
        "security196",
        "ops196",
        "audit196",
        "Ｄｅｖｅｌｏｐｅｒ１９６",
        "demo-196",
    ):
        with pytest.raises(ValueError):
            enroll(home, "worker-b", "DEVELOPER", subject=subject)
    for uid, role in (
        ("worker-a", "INDEPENDENT_SECURITY"),
        ("security196", "DEVELOPER"),
        ("worker-b", "OPS"),
    ):
        with pytest.raises(ValueError):
            enroll(home, uid, role, subject="new-subject")
    assert list(m2_registry.principals(home.PRIVATE)) == ["worker-a"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("ORCHESTRAIL_DISPATCH_MODE", "LOCAL_TICK"),
        ("ORCHESTRAIL_NODE", "mn01-196"),
        ("ORCHESTRAIL_NODE_DEPLOYMENT", "REMOTE"),
        ("ORCHESTRAIL_TEMPORAL_NAMESPACE", "default"),
        ("ORCHESTRAIL_TEMPORAL_TASK_QUEUE", "orchestrail-196"),
        ("ORCHESTRAIL_TEMPORAL_TASK_QUEUE", "orchestrail-node-another"),
        ("ORCHESTRAIL_TEMPORAL", None),
        ("ORCHESTRAIL_GITLAB_PROJECTS_DIR", "other"),
        ("ORCHESTRAIL_NODE_CONTROL", "http://localhost:28451"),
    ],
)
def test_no_ambient_or_legacy_fallback(home, field, value):
    import injection

    folder = prepared(home)
    if value:
        private(folder / field, value)
    else:
        (folder / field).unlink()
    for role in ("control", "node", "relay", "m2-api", "api", "worker"):
        with pytest.raises((OSError, ValueError)):
            injection.settings(home.ROOT, role)


def test_partial_preparation_never_replaces_existing_template(home):
    import m2

    occupied = home.ROOT / "relay.plist"
    private(occupied, "reserved")
    with pytest.raises(FileExistsError):
        prepared(home)
    assert occupied.read_text() == "reserved"
    assert not (home.PRIVATE / "infra/m2").exists()
    assert not (home.ROOT / "node.plist").exists()
    assert not (home.ROOT / "control.plist").exists()
    with pytest.raises(ValueError):
        m2.prepare(home.ROOT, answers("mn01-196", ORG, secrets.token_hex(), "ISOLATED"))
    assert not (home.PRIVATE / "infra/m2").exists()


def test_trust_mode_pin_and_web_boundary(home, monkeypatch):
    import injection

    folder = prepared(home)
    trust = folder / "trust.json"
    assert trust.stat().st_mode & 0o777 == 0o600
    monkeypatch.setenv("ORCHESTRAIL_NODE_TRUST_FILE", str(trust))
    assert auth.trust("new-node")["org_id"] == ORG
    trust.chmod(0o644)
    with pytest.raises((OSError, ValueError)):
        auth.trust("new-node")
    with pytest.raises(ValueError):
        injection.settings(home.ROOT, "control")
    trust.chmod(0o600)
    trust.rename(folder / "other")
    trust.symlink_to(folder / "other")
    with pytest.raises(ValueError):
        auth.trust("new-node")
    edge = (ACCESS / "edge.conf").read_text()
    assert "/v2/internal/" in edge and "28451" not in edge and "28452" not in edge


def test_supervisor_fences_legacy_and_partial_start(home, monkeypatch):
    import injection
    import m1_window
    import m2

    root = home.ROOT
    prepared(home)
    fence = m1_window.Fence(SimpleNamespace(run=root / "run"))
    assert set(fence.writers()) == {*m1_window.WRITERS, *m2.SERVICES}
    assert len(m2.SERVICES) == 4
    for role in m2.SERVICES:
        data = plistlib.loads((root / (role + ".plist")).read_bytes())
        assert data["KeepAlive"] is False and data["RunAtLoad"] is True
        assert data["Label"] == m1_window.PREFIX + role
        assert data["ProgramArguments"][:2] == ["/usr/bin/env", "-i"]
        assert data["ProgramArguments"][-1] == role
        assert "EnvironmentVariables" not in data
    live = {"worker", "api"}
    disabled = set()
    broken = []
    prefix = m1_window.PREFIX

    def launch(verb, key, *args):
        name = key.split(".")[-1]
        code, out = 0, b""
        if verb == "disable":
            disabled.add(name)
        elif verb == "enable":
            disabled.remove(name)
        elif verb == "print":
            code = 0 if name in live else 113
            out = b"state = running"
        elif verb == "bootout":
            assert name in disabled
            live.remove(name)
        elif verb == "print-disabled":
            out = b"\n".join(
                ('"' + prefix + n + '" => disabled').encode() for n in disabled
            )
        elif verb == "bootstrap":
            role = plistlib.loads((root / args[0]).read_bytes())["Label"].removeprefix(
                prefix
            )
            assert role not in disabled and role in m2.SERVICES
            if role in broken:
                code = 1
            else:
                live.add(role)
        else:
            pytest.fail("unexpected supervisory command")
        return SimpleNamespace(returncode=code, stdout=out)

    monkeypatch.setattr(m2, "launch", launch)
    assert m2.supervise(root, "stop")
    assert not live and disabled == {"api", "worker", *m2.SERVICES}
    with pytest.raises(ValueError):
        injection.settings(root, "control")
    private(fence.flag, "closed")
    with pytest.raises(ValueError):
        m2.supervise(root, "start")
    fence.flag.unlink()
    edge = root / "deploy/mn01/access/edge.conf"
    edge.parent.mkdir(mode=0o700, parents=True)
    private(edge, (ACCESS / "edge.conf").read_bytes())
    private(root / "edge.conf", edge.read_text().replace("@ROOT@", str(root)))
    monkeypatch.setattr(injection, "settings", lambda *args: {})
    broken.append("relay")
    with pytest.raises(ValueError):
        m2.supervise(root, "start")
    assert not live and (root / "run/m2.stopped").is_file()
    broken.clear()
    assert m2.supervise(root, "start") and live == set(m2.SERVICES)
    assert disabled == {"worker", "api"}
    assert m2.supervise(root, "status")
    assert m2.supervise(root, "stop") and not live


def test_no_shared_session_even_after_worker_restart(home):
    from m2_engineer import Business

    sid = secrets.token_urlsafe()
    first, review = SimpleNamespace(), SimpleNamespace()
    assert Business(home.ROOT).observe(first, sid)
    assert first.fresh_session
    assert not Business(home.ROOT).observe(review, sid)
    assert not hasattr(review, "fresh_session")
    assert Business(home.ROOT).observe(review, secrets.token_urlsafe())
    assert review.fresh_session


def code():
    return dict(
        workspace_kind=registry.REAL,
        files={
            key: dict(
                entries=[
                    dict(path="old.txt", truncated=False, content="original"),
                    dict(path="large.txt", truncated=True, content="prefix"),
                ]
            )
            for key in ("frontend-module", "service-module")
        },
    )


def patch(key="frontend-module", path="old.txt", operation="MODIFY", content="updated"):
    return dict(repo_key=key, path=path, operation=operation, content=content)


def test_multi_repo_business_protocol(home, monkeypatch):
    import m2_engineer

    context = code()
    profile = port.CoderProfile
    driver = live.CliAgentExecutor(
        profile, engineer.MODEL, 1, lambda: True, "key", False
    )
    rows = [
        patch(),
        patch(path="src/new.py", operation="CREATE"),
        patch(key="service-module", operation="DELETE", content=None),
    ]
    output = dict(files=rows)

    def response(payload):
        schema = payload["response_format"]["json_schema"]["schema"]
        assert schema["properties"]["files"]["minItems"] == 1
        fields = schema["$defs"]["Patch"]
        assert set(fields["required"]) == set(rows[0])
        assert fields["properties"]["repo_key"]["enum"] == list(context["files"])
        message = payload["messages"][0]["content"]
        assert "large.txt" not in message and all(
            key in message for key in context["files"]
        )
        return json.dumps(dict(output=output)).encode()

    monkeypatch.setattr(driver, "request", response)
    result = port.validate(profile, context, driver.execute_coding(context))
    m2_engineer.proposal(context, result)
    for key in ("content", "operation"):
        output["files"] = [dict(rows[-1])]
        output["files"][0].pop(key)
        with pytest.raises(live.Failure):
            driver.execute_coding(context)


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [patch(), patch()],
        [patch(key="other")],
        [patch(path="../escape.py")],
        [patch(path="large.txt")],
        [patch(path="missing.txt")],
        [patch(operation="CREATE")],
        [patch(path=".git/config")],
        [patch(path="src/.env.py")],
        [patch(path="/file.txt")],
        [patch(content="original")],
        [patch(content="password=" + "x" * 28)],
        [patch(operation="DELETE")],
        [patch(operation="DELETE", path="none.txt", content=None)],
    ],
)
def test_bad_proposal_never_reaches_checkout(home, rows):
    from m2_engineer import proposal

    with pytest.raises(ValueError):
        proposal(code(), port.validate(port.CoderProfile, code(), dict(files=rows)))


def test_linked_input_cannot_escape(home):
    from orchestrail_v2.workspace.platform import child

    folder = home.ROOT / "lab"
    other = home.ROOT / "elsewhere"
    other.mkdir()
    (folder / "link").symlink_to(other)
    with pytest.raises((ValueError, OSError)):
        child(folder, changes.name("link/sample.py"))
    assert not os.listdir(other)


def test_business_signature_pkce_and_tenant_claim(home, monkeypatch):
    import base64
    import hashlib
    from urllib.parse import parse_qs, urlsplit

    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from device import COOKIE
    from fastapi.testclient import TestClient
    from joserfc import jwt
    from joserfc.jwk import RSAKey
    import m2

    monkeypatch.syspath_prepend(str(ACCESS.parent))
    demo = device(home.PRIVATE, "device.pub")
    key = enroll(home, "worker-a", "DEVELOPER")
    origin = "https://test.invalid"
    secret = secrets.token_urlsafe()
    target = "https://issuer.invalid"
    app = home.issuer_app(origin, target, home.PRIVATE, secret, home.SUBJECT)
    verifier = secrets.token_urlsafe(40)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    params = dict(
        client_id=home.CLIENT,
        redirect_uri=origin + home.CALLBACK,
        response_type="code",
        scope="openid",
        state=secrets.token_urlsafe(),
        nonce=secrets.token_urlsafe(),
        code_challenge=challenge,
        code_challenge_method="S256",
    )
    with TestClient(app, base_url=target, follow_redirects=False) as test:
        page = test.get("/authorize", params=params)
        assert page.status_code == 200
        data = (home.PRIVATE / "request").read_bytes()
        number = hashlib.sha256(data).hexdigest()[:12].upper()
        assert number in page.text

        def submit(signer):
            proof = signer.sign(data, ec.ECDSA(hashes.SHA256()))
            return m2.operate(
                home.ROOT, ["approve"], answers("worker-a", number, proof.hex())
            )

        with pytest.raises(InvalidSignature):
            submit(demo)
        assert not (home.PRIVATE / "approval").exists()
        assert submit(key)
        # Reproduce the edge's /device/ prefix removal on synthetic requests.
        headers = {"Origin": origin, "Cookie": COOKIE + "=" + page.cookies.get(COOKIE)}
        result = test.post("/confirm", headers=headers)
        assert result.status_code == 303
        assert test.post("/confirm", headers=headers).status_code == 403
        redirect = parse_qs(urlsplit(result.headers["location"]).query)
        token = test.post(
            "/token",
            auth=(home.CLIENT, secret),
            data=dict(
                grant_type="authorization_code",
                code=redirect["code"][0],
                redirect_uri=params["redirect_uri"],
                code_verifier=verifier,
            ),
        )
        assert token.status_code == 200
        pub = RSAKey.import_key(test.get("/keys").json()["keys"][0])
        claims = jwt.decode(token.json()["id_token"], pub, algorithms=["RS256"]).claims
        assert claims["sub"] == "subject-worker-a" and claims["roles"] == ["DEVELOPER"]
        assert claims["org_id"] == ORG and claims["iss"] == target
        assert claims["nonce"] == params["nonce"]
