import json
import runpy
import pytest
from sqlalchemy import text
from fastapi import HTTPException
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from starlette.responses import RedirectResponse

from orchestrail_v2.api import drill190
from orchestrail_v2.api.app import create_app
from orchestrail_v2.persistence import models as m
from orchestrail_v2.persistence.seed import seed_v2_1_demo_data

b = runpy.run_path(str(Path(__file__).parents[1] / "deploy/mn01/bootstrap190.py"))


def test_locked():
    url = make_url("postgresql+psycopg://127.0.0.1:15433/ot190_2471_receipt")
    assert drill190.endpoint(url, b["TARGET"])
    for other in (
        url.set(port=15432),
        url.set(database="postgres"),
        url.update_query_dict({"host": "localhost"}),
    ):
        assert not drill190.endpoint(other, b["TARGET"])
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from orchestrail_v2.api import engine

    factory = sessionmaker(create_engine(url))
    with pytest.raises(HTTPException):
        engine.pending(factory)
    with TestClient(b["portal"](), base_url=b["ORIGIN"]) as c:
        assert c.get("/v2/ready").status_code == 401
        assert c.get(b["LOGIN"]).status_code == 403
        assert c.post("/v2/tasks", json=b["DRAFT"]).status_code == 403


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
def test_personal(monkeypatch, backend, request, tmp_path):
    from orchestrail_v2.api import engine as runner, lab
    from orchestrail_v2.api.local_gitlab import LocalGitLab

    monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
    monkeypatch.setenv("ORCHESTRAIL_LAB", str(tmp_path / b["TARGET"]))
    monkeypatch.setenv("ORCHESTRAIL_TEMPORAL_TASK_QUEUE", b["TARGET"])
    monkeypatch.setattr(runner, "NODE", b["TARGET"])
    for key in ("MINIO", "DOCKER_IMAGE", "GITLAB_BASE_URL"):
        monkeypatch.delenv("ORCHESTRAIL_" + key, raising=False)
    url = "sqlite:///" + str(tmp_path / "steps.db")
    if backend == "postgres":
        engine, env = request.getfixturevalue("cluster")
        url = env["ORCHESTRAIL_DATABASE_URL"]
        with engine.begin() as db:
            db.execute(
                text(
                    "TRUNCATE projects,users,idempotency_operations,control_audit,emergency_halts CASCADE"
                )
            )

    issuer = "https://id.invalid"
    for key, value in dict(
        ISSUER=issuer,
        STATE_SECRET=secrets.token_hex(),
        CALLBACK_URL=b["ORIGIN"] + b["CALLBACK"],
    ).items():
        monkeypatch.setenv("ORCHESTRAIL_OIDC_" + key, value)

    class Provider:
        async def authorize_redirect(self, request, url, state):
            return RedirectResponse(
                issuer + "/authorize?state=" + state, status_code=302
            )

        async def authorize_access_token(self, request):
            return dict(
                id_token=secrets.token_hex(), userinfo=dict(iss=issuer, sub="synthetic")
            )

    app = create_app(url, env="production", allow_sandbox_auth=False, oidc=Provider())
    git = app.state.pilot = LocalGitLab()
    factory = app.state.session_factory
    factory.configure(info={"pilot": git})
    with TestClient(
        b["portal"](app), base_url=b["ORIGIN"], follow_redirects=False
    ) as c:

        def login():
            res = c.get(b["LOGIN"])
            state = parse_qs(urlsplit(res.headers["location"]).query)["state"][0]
            return c.get(b["CALLBACK"], params={"state": state, "code": "synthetic"})

        assert "FAILED" in login().headers["location"]
        assert c.get("/v2/ready").status_code == 401

        with app.state.session_factory() as db:
            seed_v2_1_demo_data(db, projects_only=True)
            u = db.get(m.UserRow, "wang")
            u.oidc_issuer = issuer
            u.oidc_subject = "synthetic"
            db.commit()
        assert login().headers["location"] == "/"
        assert c.get("/v2/ready").status_code == 403
        with app.state.session_factory.begin() as db:
            p = db.get(m.ProjectRow, "mall-core")
            p.repos_json = json.dumps(
                [
                    dict(
                        repo_key=k,
                        status="READY",
                        baseline=v,
                        node=b["TARGET"],
                        target_branch=b["TARGET"],
                    )
                    for k, v in b["HEADS"].items()
                ]
            )
        assert c.get("/v2/ready").json() == dict(task=None, run=None)

        def post(path, body):
            return c.post(
                path,
                json=body,
                headers={"Origin": b["ORIGIN"], "Sec-Fetch-Site": "same-origin", "Idempotency-Key": uuid4().hex},
            )

        assert post("/v2/tasks", dict(b["DRAFT"], title="other")).status_code == 403
        res = post("/v2/tasks", b["DRAFT"])
        assert res.status_code == 201
        task = res.json()["task_id"]
        assert post("/v2/tasks", b["DRAFT"]).status_code == 403
        path = "/v2/tasks/" + task + "/revisions"
        assert drill190.submitted(app.state.session_factory, b["TARGET"]) is None
        assert (
            post(
                "/v2/tasks/" + next(iter(drill190.FIRST)) + "/revisions", b["SUBMIT"]
            ).status_code
            == 403
        )
        res = post(path, b["SUBMIT"])
        assert res.status_code == 202
        assert c.get("/v2/ready").json() == dict(task=task, run=res.json()["run_id"])
        assert post(path, b["SUBMIT"]).status_code == 403

        run = res.json()["run_id"]

        def current():
            r = c.get("/v2/step")
            assert r.status_code == 200, r.text
            return r.json()

        def click(suffix, status=200):
            step = current()
            assert step["path"].endswith(suffix), step
            assert post(step["path"], dict(step["body"], extra=True)).status_code == 403
            response = post(step["path"], step["body"])
            assert response.status_code == status, response.text
            return response.json()

        assert not current().get("path")
        runner.tick(factory)
        click("/resolve", 202)
        runner.tick(factory)
        runner.tick(factory)
        click("/repo-write-grants")
        runner.tick(factory)
        with factory() as db:
            heads = db.get(m.Execution, run).data["heads"]
        for key, head in heads.items():
            git.seed(run, key, head)
            tree = git.bare(run, key)
            lab.git(tree, "branch", b["TARGET"], head)
            lab.git(tree, "branch", "reserved", head)
            (tree / "mrs.json").write_text(
                json.dumps(
                    [
                        dict(
                            iid=1,
                            state="opened",
                            source_branch="reserved",
                            target_branch="main",
                            sha=head,
                        )
                    ]
                )
            )
        runner.tick(factory)
        runner.tick(factory)
        assert click("/delivery-preflight")["ready"]
        click("/resolve", 202)
        initial = current()
        assert click("/execute", 422)["error"]["code"] == "DELIVERY_RESULT_UNKNOWN"
        assert post(initial["path"], initial["body"]).status_code == 403
        assert git.perform.lost == 1 and len(git.pushes) == 2
        cursor = len(git.requests)
        assert click("/reconcile")["reconcile_outcome"] == "MR_VERIFIED"
        assert [v for _, v, _ in git.requests[cursor:]] == ["GET"] * 5
        click("/resolve", 202)
        for _ in range(3):
            runner.tick(factory)
        plan = click("/delivery-preflight")
        assert all(
            r["re_delivery_branch"] == "UPDATE_OPEN_MR" for r in plan["repositories"]
        )
        click("/resolve", 202)
        assert current()["facts"]["delivery"] != initial["facts"]["delivery"]
        assert click("/execute")["can_enter_acceptance"]
        assert not current().get("path")
        assert len(git.pushes) == 4 and [
            v for _, v, _ in git.requests if v != "GET"
        ] == ["POST", "POST", "PUT", "PUT"]
        for key, head in heads.items():
            tree = git.bare(run, key)
            assert lab.git(tree, "rev-parse", "main") == head
            first, second = json.loads((tree / "mrs.json").read_text())
            assert (
                first["iid"] == 1
                and first["sha"] == head
                and first["state"] == "opened"
            )
            assert second["iid"] == 2 and second["target_branch"] == b["TARGET"]
