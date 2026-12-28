from dataclasses import replace
from types import SimpleNamespace
import httpx
import pytest
from orchestrail_v2.api.receipt190 import ReceiptGuard, FIRST
from orchestrail_v2.delivery.port import RepoDeliveryRequest


def test_one_receipt():
    task, run, revision, delivery = [c * 32 for c in "abcd"]
    req = RepoDeliveryRequest(
        delivery,
        task,
        revision,
        "shop-web",
        "/unused",
        "https://127.0.0.1:19443/mall-core/shop-web.git",
        "mall-core/shop-web",
        "orchestrail/" + run + "-1",
        "g3-190-2471-receipt",
        "e" * 40,
        "fixture",
        "fixture",
    )
    calls = []

    def accepted(request, kind, previous):
        calls.append(kind)
        return SimpleNamespace(
            real_remote_writes=1, remote_head_sha=request.tested_commit_sha, mr_ref="!2"
        )

    def bind(identifier):
        return ReceiptGuard(
            accepted,
            task=identifier,
            run=run,
            revision=revision,
            delivery=delivery,
            approved={"shop-web": "e" * 40, "order-api": "f" * 40},
        )

    for forbidden in FIRST:
        with pytest.raises(ValueError):
            bind(forbidden)
    gate = bind(task)
    for change in [
        dict(target_branch="main"),
        dict(source_branch="main"),
        dict(delivery_id="f" * 32),
        dict(tested_commit_sha="0" * 40),
    ]:
        with pytest.raises(ValueError):
            gate(replace(req, **change), "MR", None)
    with pytest.raises(ValueError):
        gate(req, "MR", "!1")
    assert not calls
    gate(req, "PUSH", None)
    with pytest.raises(httpx.ReadTimeout):
        gate(req, "MR", None)
    with pytest.raises(ValueError):
        gate(req, "MR", None)
    assert calls == ["PUSH", "MR"] and gate.lost == 1 and gate.frozen


def test_live_adapter_fake_transport(monkeypatch, tmp_path):
    """Real LiveGitLab D2 checks and MR client, synthetic HTTP only. No Git transport."""
    import json
    import secrets
    from fastapi import HTTPException
    from orchestrail_v2.api.drill190 import Scope
    from orchestrail_v2.infra.gitlab import LiveGitLab

    task, run, revision, delivery = [c * 32 for c in "abcd"]
    scope = Scope(task, revision, run, "g3-190-2471-receipt")
    path = "mall-core/shop-web"
    head = "1" * 40
    sha = "2" * 40
    observer, writer = secrets.token_hex(), secrets.token_hex()
    projects = {
        "shop-web": dict(path=path, id=2, bot=4, token_id=12),
        "order-api": dict(path="mall-core/order-api", id=1, bot=3, token_id=11),
    }
    monkeypatch.delenv("ORCHESTRAIL_GITLAB_OBSERVER", raising=False)
    monkeypatch.delenv("ORCHESTRAIL_GITLAB_CA_BUNDLE", raising=False)
    monkeypatch.delenv("ORCHESTRAIL_MN01_ADMIN_CHECK", raising=False)
    for k, v in dict(
        LAB=str(tmp_path),
        GITLAB_BASE_URL="https://127.0.0.1:19443",
        GITLAB_USERS=json.dumps({"wang": 5}),
        GITLAB_PROJECTS=json.dumps(projects),
        GITLAB_OBSERVER_ORDER_API=secrets.token_hex(),
        GITLAB_OBSERVER_SHOP_WEB=observer,
        GITLAB_TOKEN_SHOP_WEB=writer,
    ).items():
        monkeypatch.setenv("ORCHESTRAIL_" + k, v)
    service = LiveGitLab()
    service.http.close()
    service.drill190 = scope
    service.admin_check = "statistics-403"
    observed = dict(id=13, user_id=6, active=True, revoked=False, scopes=["read_api"])
    token = dict(
        id=12, user_id=4, active=True, revoked=False, scopes=["write_repository", "api"]
    )
    rules = dict(
        name="main",
        allow_force_push=False,
        merge_access_levels=[{"access_level": 40}],
        push_access_levels=[{"access_level": 0}],
    )
    routes = {
        "user": dict(bot=True, id=4, state="active", is_admin=False),
        "users/4": dict(id=4, state="active", is_admin=False),
        "users/5": dict(id=5, state="active", bot=False),
        "projects/2/access_tokens/13": dict(observed, access_level=40),
        "projects/2/access_tokens/12": dict(token, access_level=30),
        "projects/2": dict(
            id=2, path_with_namespace=path, default_branch="main", archived=False
        ),
        "projects/2/protected_branches": [rules, dict(rules, name=scope.target)],
        "projects/2/repository/branches/" + scope.target: dict(
            protected=True, can_push=False
        ),
        "projects/2/repository/branches/main": dict(protected=True, can_push=False),
        "projects/" + path + "/repository/branches/" + scope.target: dict(
            commit=dict(id=head)
        ),
        **{
            f"projects/2/members/all/{uid}": dict(
                id=uid, state="active", access_level=30
            )
            for uid in [4, 5]
        },
    }
    methods = []
    items = []

    def respond(request):
        route = request.url.path.removeprefix("/api/v4/")
        methods.append(request.method)
        if route == "personal_access_tokens/self":
            return httpx.Response(
                200,
                json=observed
                if request.headers["PRIVATE-TOKEN"] == observer
                else token,
            )
        if route == "application/statistics":
            return httpx.Response(
                403,
                json={"message": "403 Forbidden"},
                headers={
                    "x-request-id": "fixture",
                    "x-gitlab-meta": '{"correlation_id":"fixture"}',
                },
            )
        if route == "projects/" + path + "/merge_requests":
            if request.method == "POST":
                data = json.loads(request.content)
                assert (
                    data["target_branch"] == scope.target
                    and data["source_branch"] == "orchestrail/" + run + "-1"
                )
                items.append(
                    dict(
                        data,
                        iid=2,
                        sha=sha,
                        state="opened",
                        source_project_id=2,
                        target_project_id=2,
                    )
                )
                return httpx.Response(201, json=items[0])
            return httpx.Response(200, json=items)
        assert request.method == "GET"
        return httpx.Response(200, json=routes[route])

    row = SimpleNamespace(
        repo_key="shop-web",
        task_id=task,
        revision_id=revision,
        delivery_id=delivery,
        tested_commit=sha,
        target_head=head,
        target_branch=scope.target,
        previous_mr_ref=None,
    )
    req = service.request(run, row, "orchestrail/" + run + "-1")
    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        service.http = service.service._http = client
        rules["allow_force_push"] = True
        with pytest.raises(HTTPException) as error:
            service.perform(req, "MR", None)
        assert error.value.status_code == 422 and not items
        rules["allow_force_push"] = False
        protections = routes["projects/2/protected_branches"]
        target_rule = protections.pop()
        with pytest.raises(HTTPException):
            service.perform(req, "MR", None)
        protections.append(target_rule)
        for name, value in [
            ("allow_force_push", True),
            ("merge_access_levels", [{"access_level": 30}]),
            ("push_access_levels", [{"access_level": 30}]),
        ]:
            original = target_rule[name]
            target_rule[name] = value
            with pytest.raises(HTTPException):
                service.perform(req, "MR", None)
            target_rule[name] = original
        for bad in [
            replace(req, frozen_target_head="3" * 40),
            replace(req, target_branch="main"),
            replace(req, task_id="f" * 32),
        ]:
            with pytest.raises(HTTPException):
                service.perform(bad, "MR", None)
        assert not items
        guard = ReceiptGuard(
            service.perform,
            task=task,
            run=run,
            revision=revision,
            delivery=delivery,
            approved={"order-api": "f" * 40, "shop-web": sha},
        )
        with pytest.raises(httpx.ReadTimeout):
            guard(req, "MR", None)
        assert len(items) == guard.lost == methods.count("POST") == 1
        before = len(methods)
        result = service.service.reconcile_repo(req)
        assert (
            result.mr_ref == "!2"
            and methods[before:]
            and set(methods[before:]) == {"GET"}
        )
        print("G3 MOCK HTTP", methods.count("POST"), len(methods) - before)
