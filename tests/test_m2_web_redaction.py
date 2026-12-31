"""M-2 write-only inputs, logs, DB, receipts and deployment diagnostic boundaries."""

import base64
import hashlib
import json
import logging
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey
import pytest

from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.workspace import registry
import test_m2_web_onboarding as web
import test_m2_runtime as rt
from test_mn01_review import home as installation
from test_secret_redaction_guard import scan
from test_secret_redaction_onboarding import dump, scan as clean
from test_web_project_onboarding import lifecycle

home = installation
SOURCES = {
    name: rt.ACCESS / (name + ".py")
    for name in ("service", "direct197", "device", "m2", "m1_audit", "m1_project",
                 "injection", "m2_runtime", "m2_registry")
}
SOURCES["project_onboarding"] = rt.ACCESS.parents[2] / "src/orchestrail_v2/api/project_onboarding.py"
for name in ("test_m2_runtime", "test_m2_web_onboarding", "test_m2_web_redaction"):
    SOURCES[name] = Path(__file__).with_name(name + ".py")


@pytest.mark.parametrize("name", SOURCES)
def test_diagnostic_ast(name):
    path = SOURCES[name]
    source = path.read_text()
    assert not scan(path, source)
    for owner, method in (("traceback", "print"), ("logging", "exception(")):
        assert f"{owner}.{method}" not in source


def test_device_pkce_and_single_role_claim(home, monkeypatch, capfd, caplog):
    from device import COOKIE
    import m2

    monkeypatch.syspath_prepend(str(rt.ACCESS.parent))
    issuer = "https://issuer.invalid"
    monkeypatch.setattr(home, "ISSUER", issuer)
    rt.device(home.PRIVATE, "device.pub")
    signing = rt.enroll(home, web.ADMIN, web.ROLE)
    secret = secrets.token_urlsafe()
    challenge = secrets.token_urlsafe(40)
    code = base64.urlsafe_b64encode(hashlib.sha256(challenge.encode()).digest()).rstrip(b"=")
    app = home.issuer_app(rt.ORIGIN, issuer, home.PRIVATE, secret, home.SUBJECT)
    callback = rt.ORIGIN + home.CALLBACK
    with TestClient(app, base_url=issuer, follow_redirects=False) as client:
        page = client.get("/authorize", params=dict(
            client_id=home.CLIENT, redirect_uri=callback, response_type="code", scope="openid",
            state=secrets.token_urlsafe(), nonce=secrets.token_urlsafe(),
            code_challenge=code.decode(), code_challenge_method="S256",
        ))
        assert page.is_success
        data = (home.PRIVATE / "request").read_bytes()
        proof = signing.sign(data, ec.ECDSA(hashes.SHA256()))
        number = hashlib.sha256(data).hexdigest()[:12].upper()
        assert m2.operate(home.ROOT, ["approve"], rt.answers(web.ADMIN, number, proof.hex()))
        result = client.post("/confirm", headers={
            "Origin": rt.ORIGIN, "Cookie": COOKIE + "=" + page.cookies.get(COOKIE),
        })
        assert result.status_code == 303
        redirect = parse_qs(urlsplit(result.headers["location"]).query)
        reply = client.post("/token", auth=(home.CLIENT, secret), data=dict(
            grant_type="authorization_code", code=redirect["code"][0],
            redirect_uri=callback, code_verifier=challenge,
        ))
        public = RSAKey.import_key(client.get("/keys").json()["keys"][0])
        claims = jwt.decode(reply.json()["id_token"], public, algorithms=["RS256"]).claims
        assert claims["sub"] == "subject-" + web.ADMIN
        assert claims["roles"] == [web.ROLE] and claims["org_id"] == rt.ORG
        clean([data.decode(), proof.hex(), secret, challenge], page.text, caplog.text, capfd.readouterr())
    with web.cluster(home):
        monkeypatch.setenv("ORCHESTRAIL_OIDC_ISSUER", issuer)
        monkeypatch.setenv("ORCHESTRAIL_OIDC_STATE_SECRET", secrets.token_hex())
        provider = rt.Provider(issuer)
        provider.claims = dict(claims)
        app = rt.create_app(home.database("api"), env="production", oidc=provider)
        app.state.m2 = True
        try:
            with TestClient(home.protect(app, rt.ORIGIN), base_url=rt.ORIGIN) as client:
                assert client.get(home.CALLBACK).is_success
                assert client.get("/v2/me").json()["capabilities"]["can_manage_project_onboarding"]
                for roles in ([web.ROLE, "DEVELOPER"], ["INDEPENDENT_SECURITY"], []):
                    provider.claims["roles"] = roles
                    assert client.get(home.CALLBACK).status_code == 401
        finally:
            app.state.engine.dispose()


def test_web_persistence_and_diagnostics(home, monkeypatch, caplog, capfd):
    from m1_audit import audit
    import m1_project
    import m2_registry

    caplog.set_level(logging.DEBUG)
    with web.online(home, monkeypatch) as w:
        row = w.form["repos"][0]
        w.form["member_bindings"][0]["rights"]["accept_repos"] = []
        fields = ("delivery_token", "observer_token")
        values = [row[field] for field in fields]
        loaded = json.loads(json.dumps(w.form), object_pairs_hook=home.private_object)
        assert type(loaded) is type(loaded["repos"][0]) is PrivateDict
        with pytest.raises(ValueError):
            home.private_object([("key", values[0]), ("key", values[1])])
        surfaces = [loaded, repr(loaded)]
        for value in values:
            surfaces.append(web.send(w.manager, web.BASE, w.form, 422,
                                     **{"Idempotency-Key": "repeat-" + value[-8:]}))
        invalid = PrivateDict(w.form, name=values[0][:8])
        surfaces.append(web.send(w.manager, web.BASE, invalid, 422))
        surfaces.append(web.send(w.client, web.BASE, w.form, 403))
        surfaces.append(web.send(w.manager, web.BASE, w.form, 201))
        # The offline pin must read a least-privilege Web installation too.
        monkeypatch.setattr(m1_project, "ORIGIN", w.form["origin"])
        monkeypatch.setattr(m1_project, "PROJECT", row["project_path"])
        current = m2_registry.checked(w.root)
        assert current[rt.PROJECT]["admission"]["accept"] == {rt.OWNER: []}
        surfaces.append(repr(current))
        duplicate = w.manager.post(web.BASE, content=b'{"k":1,"k":2}',
                                   headers={"Content-Type": "application/json"})
        assert duplicate.status_code == 403
        oversized = w.manager.post(web.BASE, content=b" " * (128 * 1024 + 1))
        assert oversized.status_code == 413
        surfaces.extend([duplicate.text, oversized.text])
        replacement = PrivateDict(repo_key=rt.REPO)
        for name in ("bot_user_id", "observer_bot_id", "delivery_token_id", "observer_token_id"):
            replacement[name] = row[name]
        for field in fields:
            replacement[field] = secrets.token_urlsafe(35)
            values.append(replacement[field])
        change = PrivateDict(rotations=[replacement], expected_config_version=1, reason="rotate")
        surfaces.append(web.send(w.manager, web.ITEM + "/credentials/rotate", change))
        surfaces.append(w.manager.get(web.ITEM).text)
        surfaces.append(web.send(w.manager, web.ITEM + "/lifecycle",
                                 lifecycle("WITHDRAW", 2, confirm_project_id=rt.PROJECT)))
        with w.admin() as db:
            surfaces.extend([dump(db), audit(db.connection(), "0009")])
        infra = home.PRIVATE / "infra"
        assert not list((infra / "projects").iterdir())
        assert not (infra / "projects.pending").exists()
        files = [p.read_bytes() for p in infra.rglob("*") if p.is_file()]
        files.append((home.ROOT / "pg.log").read_bytes())
        clean(values, surfaces, files, caplog.text, capfd.readouterr())


def test_optional_origin_fence(home, monkeypatch, capfd, caplog):
    import injection
    import m2

    value = secrets.token_urlsafe()
    assert m2.prepare(home.ROOT, rt.answers("runner", rt.ORG, value, "ISOLATED"))
    key = "ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST"
    path = home.PRIVATE / "infra/m2" / key
    assert key not in injection.isolated(home.ROOT, "m2-api")
    allowed = ["http://10.1.1.2:8182", "http://172.31.0.1:8081", "http://192.168.3.7:8181"]
    for item in allowed:
        assert registry.web_origin(item, registry.HTTP, True)
        assert not registry.web_origin(item, registry.HTTP, False)
    for item in (value, "http://127.0.0.1:8800", "http://10.0.0.1", "http://169.254.1.2:44",
                 "http://example.invalid:8080", "http://192.0.2.1:8800"):
        rt.private(path, item)
        with pytest.raises(ValueError):
            injection.isolated(home.ROOT, "m2-api")
        path.unlink()
    rt.private(path, ",".join(allowed[:2]))
    for role in ("control", "node"):
        assert key not in injection.isolated(home.ROOT, role)
    for role in ("relay", "m2-api"):
        monkeypatch.setenv(key, injection.isolated(home.ROOT, role)[key])
        assert registry.intranet_origins() == allowed[:2]
        assert not registry.web_origin(allowed[2], registry.HTTP, True)
    clean([value], capfd.readouterr(), caplog.text)
