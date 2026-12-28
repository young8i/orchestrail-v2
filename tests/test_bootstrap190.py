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
def test_personal(monkeypatch, backend, request):
    url = "sqlite://"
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
                headers={"Origin": b["ORIGIN"], "Idempotency-Key": uuid4().hex},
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
