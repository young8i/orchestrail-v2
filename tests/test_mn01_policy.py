"""Only synthetic GitLab replies and data-only prompts. No CLI or network."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException

from orchestrail_v2.ai import port
from orchestrail_v2.ai.drivers import engineer, live
from orchestrail_v2.api import lab
from orchestrail_v2.infra.gitlab import LiveGitLab
import test_mn01_fullstack as fullstack
from test_mn01_fullstack import private

installation = fullstack.installation


def test_device_roles_bind_to_individual_codes_in_reverse_order(installation):
    import base64
    import hashlib
    import secrets
    from urllib.parse import parse_qs, urlsplit
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from fastapi.testclient import TestClient
    from joserfc import jwt
    from joserfc.jwk import RSAKey
    from device import COOKIE
    from orchestrail_v2.infra.identity import permits

    service = installation.service
    directory = service.PRIVATE
    keys = {}
    for user, role in (
        (service.SUBJECT, "DEVELOPER"),
        ("security196", "INDEPENDENT_SECURITY"),
        ("audit196", "AUDITOR"),
        ("ops196", "OPS"),
    ):
        key = keys[user, role] = ec.generate_private_key(ec.SECP256R1())
        name = "device.pub" if role == "DEVELOPER" else "infra/identities/" + user + ".pub"
        private(
            directory / name,
            key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            ),
        )
    origin, issuer = "https://site.invalid", "https://issuer.invalid"
    secret = secrets.token_urlsafe()
    app = service.issuer_app(origin, issuer, directory, secret, service.SUBJECT)
    with TestClient(app, base_url=issuer, follow_redirects=False) as client:
        jwk = RSAKey.import_key(client.get("/keys").json()["keys"][0])
        pending = []
        for (user, role), key in keys.items():
            verifier = secrets.token_urlsafe(40)
            digest = hashlib.sha256(verifier.encode()).digest()
            args = dict(
                client_id=service.CLIENT,
                redirect_uri=origin + service.CALLBACK,
                scope="openid",
                response_type="code",
                code_challenge_method="S256",
                state=secrets.token_urlsafe(),
                nonce=secrets.token_urlsafe(),
                code_challenge=base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            )
            assert client.get("/authorize", params=args).status_code == 200
            challenge = (directory / "request").read_bytes()
            private(directory / "approval", key.sign(challenge, ec.ECDSA(hashes.SHA256())))
            headers = {"origin": origin, "cookie": COOKIE + "=" + client.cookies.get(COOKIE)}
            confirmation = client.post("/confirm", headers=headers)
            assert confirmation.status_code == 303
            query = parse_qs(urlsplit(confirmation.headers["location"]).query)
            body = dict(
                grant_type="authorization_code",
                code=query["code"][0],
                redirect_uri=args["redirect_uri"],
                code_verifier=verifier,
            )
            pending.append((body, user, role, args["nonce"]))
        for body, user, role, nonce in reversed(pending):
            auth = (service.CLIENT, secret)
            token = client.post("/token", data=body, auth=auth)
            assert token.status_code == 200
            claims = jwt.decode(token.json()["id_token"], jwk, algorithms=["RS256"]).claims
            assert (claims["iss"], claims["sub"], claims["roles"], claims["nonce"]) == (
                issuer,
                user,
                [role],
                nonce,
            )
            assert permits(claims, service.ORG, [role])
            assert not permits(claims, service.ORG, [role, "PLATFORM_ADMIN"])
            assert client.post("/token", data=body, auth=auth).status_code == 400


def facts(p):
    member = dict(state="active", access_level=30)
    bot = dict(id=p["bot"], bot=True, state="active", is_admin=False)
    user = dict(id=7, bot=False, state="active")
    common = dict(active=True, revoked=False)
    token = dict(common, id=p["token_id"], user_id=bot["id"], scopes=["write_repository", "api"])
    observer = dict(common, id=20 + p["id"], user_id=30 + p["id"], scopes=["read_api"])
    root = f"projects/{p['id']}"
    return {
        (False, "personal_access_tokens/self"): token,
        (True, "personal_access_tokens/self"): observer,
        (True, f"{root}/access_tokens/{observer['id']}"): dict(observer, access_level=40),
        (True, f"{root}/access_tokens/{token['id']}"): dict(
            token, access_level=30, role="Developer"
        ),
        (False, "user"): bot,
        (True, f"users/{bot['id']}"): bot.copy(),
        (True, "users/7"): user,
        (False, root): dict(
            id=p["id"], path_with_namespace=p["path"], archived=False, default_branch="main"
        ),
        (False, root + "/repository/branches/main"): dict(protected=True, can_push=False),
        (True, root + "/protected_branches?per_page=100"): [
            dict(
                name="main",
                allow_force_push=False,
                push_access_levels=[dict(access_level=0)],
                merge_access_levels=[dict(access_level=40)],
            )
        ],
        **{(True, f"{root}/members/all/{uid}"): dict(member, id=uid) for uid in (7, bot["id"])},
    }


@pytest.mark.parametrize(
    "fault",
    [
        "extra_scope",
        "access_level",
        "custom_role",
        "expired",
        "observer",
        "observer_swap",
        "human_is_bot",
        "membership",
        "admin",
        "false_403",
        "force_push",
    ],
)
def test_d2_injected_pair_denies_permission_drift(installation, monkeypatch, fault):
    installation.service.configure("api")
    git = LiveGitLab()
    routes = {k: facts(p) for k, p in git.projects.items()}
    calls = []

    def read(key, path, observer=False):
        return routes[key][observer, path]

    def statistics(request):
        assert request.method == "GET" and request.url.path == "/api/v4/application/statistics"
        calls.append(request.headers["PRIVATE-TOKEN"])
        return httpx.Response(
            status[0],
            json={"message": "403 Forbidden"},
            headers={"x-request-id": "r", "x-gitlab-meta": meta[0]},
        )

    status, meta = [403], ['{"correlation_id":"r"}']
    monkeypatch.setattr(git, "get", read)
    git.http.close()
    with httpx.Client(transport=httpx.MockTransport(statistics)) as git.http:
        for key in git.projects:
            assert git.verify(key, "developer196")
            assert calls[-1] == git.secret(key)[1]
        key = "shop-web"
        row = routes[key]
        token = row[True, "projects/2/access_tokens/6"]
        if fault == "extra_scope":
            token["scopes"].append("read_api")
        elif fault == "access_level":
            token["access_level"] = 40
        elif fault == "custom_role":
            token["member_role_id"] = 1
        elif fault == "expired":
            token["expires_at"] = "2000-01-01"
        elif fault == "observer":
            row[True, "projects/2/access_tokens/22"]["access_level"] = 30
        elif fault == "observer_swap":
            row[True, "personal_access_tokens/self"]["user_id"] = 7
        elif fault == "human_is_bot":
            row[True, "users/7"]["bot"] = True
        elif fault == "membership":
            row[True, "projects/2/members/all/7"]["state"] = "blocked"
        elif fault == "admin":
            status[0] = 200
        elif fault == "false_403":
            meta[0] = '{"correlation_id":"other"}'
        else:
            row[True, "projects/2/protected_branches?per_page=100"][0]["allow_force_push"] = True
        with pytest.raises(HTTPException) as caught:
            git.credentials(key, "developer196")
        assert caught.value.status_code == 422
        assert caught.value.detail["code"] == "REAL_DELIVERY_NOT_ENABLED"
        assert all(value not in str(caught.value.detail) for value in calls)


def test_revocable_native_fullstack_binding(installation, monkeypatch):
    import direct197 as direct
    import engineer197 as launcher

    root = installation.root
    monkeypatch.setattr(launcher, "APP", root)
    monkeypatch.setattr(direct, "FLAG", root / "run/engineer-direct-197.enabled")
    monkeypatch.setattr(engineer, "_binding", None)
    monkeypatch.setattr(engineer, "_authorize", None)
    from orchestrail_v2.infra import preflight

    monkeypatch.setattr(preflight, "ENGINEER_TRIAL", None)
    private(direct.FLAG, direct.FULL_APPROVAL)
    installation.service.configure("api")
    binding = engineer._binding.__self__
    assert binding.fullstack and binding.enabled()
    assert set(binding.environment) == {
        "HOME",
        "PATH",
        "TMPDIR",
        "LANG",
        "ENGINEER_DISABLE_MEMORY",
        "ENGINEER_DISABLE_AUTOUPDATE",
    }
    context = dict(
        goal="核对两份不同状态",
        reason="修改计划",
        criteria=[dict(id="A8", title="核对", expected="paid")],
        repos={k: (lab.TEMPLATE / k / name).read_text() for k, name in lab.FILES.items()},
    )
    job = SimpleNamespace(
        phase="PLANNING",
        org="demo-196",
        project="mall-core",
        context=context,
        driver="cli_agent",
        model=engineer.MODEL,
    )
    task = SimpleNamespace(
        owner_user_id="developer196", title="独立任务", project_id=job.project, org_id=job.org
    )
    repos = [
        dict(
            repo_key=k,
            baseline="sandbox-" + k + "-1",
            target_branch="main",
            node="mn01-196",
            status="READY",
        )
        for k in lab.FILES
    ]
    project = SimpleNamespace(
        id=job.project,
        org_id=job.org,
        policy_version="policy-196",
        repos_json=json.dumps(repos),
        admission={"real_delivery_allowed": True},
    )
    rev = SimpleNamespace(
        goal=context["goal"],
        acceptance_criteria_json=json.dumps(context["criteria"]),
        delivery_mode="REAL",
        revision_no=2,
    )
    git = LiveGitLab()
    db = SimpleNamespace(info=dict(stage_gitlab=True, pilot=git))

    def permit():
        return engineer.permitted(db, job, task, project, rev, None)

    with git.http, patch.object(git, "verify", return_value=True) as verify:
        assert permit() and verify.call_count == 2
        verify.return_value = False
        assert not permit()
        rev.delivery_mode = "SIMULATION"
        assert permit()
        rev.delivery_mode = "REAL"
        project.admission["real_delivery_allowed"] = 1
        assert not permit()
        project.admission["real_delivery_allowed"] = True
        db.info["pilot"] = None
        assert not permit()
        monkeypatch.delenv("ORCHESTRAIL_GITLAB_BASE_URL")
        assert permit()
        task.owner_user_id = "other"
        assert not permit()
        task.owner_user_id = "developer196"
        private(direct.FLAG, direct.APPROVAL)
        assert not binding.enabled() and not permit()
        direct.FLAG.unlink()
        assert not direct.enabled() and not permit()

    driver = live.CliAgentExecutor(port.PlannerProfile, engineer.MODEL, 1, lambda: True, "", False)

    def input_only(payload):
        invocation = engineer.invocation(payload, port.PLANNER)
        with pytest.raises(ValueError):
            direct.direct_input(*invocation)
        prompt = direct.direct_input(*invocation, fullstack=True)
        assert context["goal"].encode() in prompt and b"A8" in prompt
        return b'{"output":{}}'

    monkeypatch.setattr(driver, "request", input_only)
    assert driver.execute(context) == {}
