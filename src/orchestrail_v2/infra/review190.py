"""One-sample review gateway for a separately authorised, private UDS listener.

Mount only behind the approved TLS identity gateway. No login, ingestion,
replacement or deletion routes. Uses the review service's ordinary auth and ACL.
"""

import os
import re
from fastapi import FastAPI, Request, Response
from ..api import auth, evidence
from ..api.execution import Actor
from ..api.errors import install_errors, fail
from ..persistence import models as m
from . import review

FIRST = "3b6fe38d4721446c9ca52461bca26929"


def scoped(service, task, sample, reviewer):
    if (
        service.state.sandbox
        or not all(re.fullmatch("[0-9a-f]{32}", value) for value in (task, sample))
        or task == FIRST
        or not reviewer
        or reviewer == "wang"
    ):
        raise ValueError("invalid review scope")
    app = FastAPI(
        docs_url=None, openapi_url=None, redoc_url=None, redirect_slashes=False
    )
    app.state.sandbox = False
    app.state.session_factory = service.state.session_factory
    install_errors(app)
    path = "/v2/quarantine/" + sample

    @app.middleware("http")
    async def restrict(request, call_next):
        if (
            request.method != "GET"
            or request.scope["raw_path"] != path.encode()
            or request.scope["query_string"]
            or request.headers.get("x-actor-id") is not None
            or request.headers.get("authorization") is not None
            or request.headers.get("transfer-encoding")
            or request.headers.get("content-length", "0") != "0"
            or request.headers.get("sec-fetch-site") not in (None, "same-origin")
            or len(request.headers.getlist("cookie")) > 1
        ):
            return Response(status_code=403, headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get(path)
    def read(request: Request, actor: Actor):
        if actor["id"] != reviewer:
            fail(403, "ROLE_FORBIDDEN")
        with app.state.session_factory() as db:
            t = db.get(m.TaskRow, task)
            a = db.get(m.ArtifactRow, sample)
            u = db.get(m.UserRow, reviewer)
            if (
                not t
                or not a
                or not u
                or not u.oidc_subject
                or not u.oidc_issuer
                or u.oidc_subject == "mn01-pilot-wang"
                or t.project_id != "mall-core"
                or t.title != "mn01 G3 190-2471"
                or t.owner_user_id != "wang"
                or t.org_id != actor["org_id"]
                or a.task_id != task
                or a.org_id != t.org_id
                or a.object_key != sample
                or a.kind != "TRACE"
                or a.sanitization_status != "QUARANTINED"
                or a.storage_bucket != "evidence-quarantine"
                or "INDEPENDENT_SECURITY" not in auth.roles(db, actor, t.project_id)
            ):
                fail(403, "ROLE_FORBIDDEN")
        return evidence.quarantine(sample, request, actor, copy=False)

    return app


def create():
    if os.getenv("ORCHESTRAIL_ALLOW_SANDBOX_AUTH") == "true":
        raise ValueError("sandbox forbidden")
    from .database import database_url
    from orchestrail_v2.api.drill190 import endpoint

    if not endpoint(database_url(os.environ["ORCHESTRAIL_DATABASE_URL"]), "g3-190-2471-receipt"):
        raise ValueError("wrong review database")
    return scoped(
        review.create(),
        *(os.environ["OT190_" + k] for k in ("TASK", "SAMPLE", "REVIEWER")),
    )
