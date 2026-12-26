import json
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from starlette.responses import RedirectResponse

from orchestrail_v2.api.app import create_app
from orchestrail_v2.persistence.models import UserRow


def test_policy_and_return(monkeypatch):
    issuer = "https://id.invalid"
    monkeypatch.setenv("ORCHESTRAIL_OIDC_STATE_SECRET", secrets.token_hex())
    monkeypatch.setenv("ORCHESTRAIL_OIDC_ISSUER", issuer)
    monkeypatch.setenv("ORCHESTRAIL_OIDC_CALLBACK_URL", "https://testserver/v2/auth/oidc/callback")
    for name in ("ORCHESTRAIL_EXECUTION", "ORCHESTRAIL_LOCAL_PILOT"):
        monkeypatch.delenv(name, raising=False)

    class Provider:
        async def authorize_redirect(self, request, url, state):
            return RedirectResponse(issuer + "/authorize?state=" + state, status_code=302)

        async def authorize_access_token(self, request):
            return dict(id_token=secrets.token_hex(), userinfo=dict(iss=issuer, sub="subject"))

    app = create_app("sqlite://", env="production", allow_sandbox_auth=True, oidc=Provider())
    with app.state.session_factory.begin() as db:
        db.add(
            UserRow(
                id="employee",
                org_id="org",
                name="Example",
                email="a@example.invalid",
                dept="dev",
                oidc_issuer=issuer,
                oidc_subject="subject",
            )
        )
    with TestClient(app, base_url="https://testserver", follow_redirects=False) as c:
        policy = dict(
            allow_sandbox_auth=False, auth_mode="oidc", oidc_login_url="/v2/auth/oidc/start"
        )
        health = c.get("/v2/health").json()
        assert {k: health[k] for k in policy} == policy
        error = c.get("/v2/me", headers={"X-Actor-Id": "wang"})
        assert error.status_code == 401 and error.json()["error"]["details"] == dict(
            policy, login_url=policy["oidc_login_url"]
        )
        start = policy["oidc_login_url"]
        callback = "/v2/auth/oidc/callback"
        for unsafe in (
            "//bad.invalid",
            "https://bad.invalid",
            "/\\evil",
            "/%2Fbad",
            "/?task=bad%0d",
            "/?task=a&task=b",
            "/?code=test",
            "/v2/auth/oidc/start",
            "/?view=admin#test",
            "/\nbad",
        ):
            assert c.get(start, params={"next": unsafe}).status_code == 422

        def begin():
            res = c.get(start, params={"next": "/?view=task&task=TASK-1024"})
            assert res.status_code == 302
            return parse_qs(urlsplit(res.headers["location"]).query)["state"][0]

        state = begin()
        private = secrets.token_hex()
        failure = c.get(callback, params={"state": "wrong", "error_description": private})
        assert failure.headers["location"] == "/?oidc_error=OIDC_STATE_MISMATCH"
        assert c.get(callback, params={"state": state, "code": "x"}).status_code == 401
        failure = c.get(
            callback, params={"state": begin(), "error": "bad", "error_description": private}
        )
        assert failure.headers["location"] == "/?oidc_error=OIDC_CALLBACK_FAILED"
        assert private not in failure.text + str(failure.headers)
        state = begin()
        success = c.get(callback, params={"state": state, "code": "x", "next": "//bad.invalid"})
        assert success.headers["location"] == "/?view=task&task=TASK-1024"
        assert c.get("/v2/me").json()["user"]["id"] == "employee"
        assert c.get(callback, params={"state": state, "code": "x"}).status_code == 401


def test_contract():
    schema = json.loads(Path("contracts/openapi.json").read_text())
    models = schema["components"]["schemas"]
    for name in ("Health", "Details"):
        assert {"allow_sandbox_auth", "auth_mode", "oidc_login_url"} <= models[name][
            "properties"
        ].keys()
    assert set(models["InfraComponents"]["required"]) == {
        "gitlab",
        "docker",
        "minio",
        "temporal",
        "oidc",
    }
    assert set(models["InfraCheck"]["required"]) == {"mode", "summary", "checked_at", "status"}
    assert schema["paths"]["/v2/admin/infra-readiness"]["get"]["security"]
    assert "302" in schema["paths"]["/v2/auth/oidc/callback"]["get"]["responses"]
