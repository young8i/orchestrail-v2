"""Isolated fail-closed loopback portal. Never loads the owner launcher."""

import json
import logging
import os
from pathlib import Path
import resource
import sys
from datetime import datetime, UTC

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse
from orchestrail_v2.api import auth
from orchestrail_v2.api.errors import install_errors
from orchestrail_v2.infra.review190 import FIRST

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / "portal-190-private"
ORIGIN = "https://127.0.0.1:19446"
LOGIN = "/v2/auth/oidc/start"
RETURN = "/v2/auth/oidc/callback"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def portal(binding=None):
    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False
    )
    app.state.sandbox = False
    install_errors(app)
    if binding:
        task, sample, user, factory = binding
        import re

        if (
            not all(re.fullmatch("[0-9a-f]{32}", k) for k in (task, sample))
            or task == FIRST
            or not user
            or user == "wang"
            or not re.fullmatch(
                "ot190-review-[a-f0-9]{32}", os.environ["OT190_SUBJECT"]
            )
            or os.environ["ORCHESTRAIL_OIDC_CALLBACK_URL"] != ORIGIN + RETURN
            or os.environ["ORCHESTRAIL_OIDC_ISSUER"] == "https://127.0.0.1:19445"
        ):
            raise ValueError("invalid scope")
        app.state.session_factory = factory

        def get_db():
            with factory() as db:
                yield db

        from orchestrail_v2.infra.identity import loopback190

        loopback190("review", ROOT)
        app.state.oidc_user190 = user
        auth.install_auth(app, get_db)
        if app.state.auth_policy["auth_mode"] != "oidc":
            raise ValueError("independent OIDC required")

    def denied(status):
        return Response(status_code=status, headers=HEADERS)

    @app.middleware("http")
    async def gate(request: Request, call_next):
        path = request.scope["path"]
        code = "denied"
        result = denied(403)
        try:
            if (
                request.url.scheme == "https"
                and request.headers.getlist("host") == ["127.0.0.1:19446"]
                and request.method == "GET"
                and request.scope["raw_path"] == path.encode()
                and not any(
                    k in request.headers
                    for k in ("x-actor-id", "authorization", "transfer-encoding")
                )
                and request.headers.get("content-length", "0") == "0"
                and len(request.headers.getlist("cookie")) <= 1
                and (not request.scope["query_string"] or (binding and path == RETURN))
            ):
                if path == "/":
                    code = "index"
                    result = HTMLResponse(
                        '<meta charset="utf-8"><h1>事项 190 · 独立安全复查</h1>'
                        + (
                            '<a href="/v2/auth/oidc/start">安全员本人登录</a> <a href="/v2/review">只读复查本次样本</a>'
                            if binding
                            else "<p>尚未绑定独立身份和样本。登录与复查均已关闭。</p>"
                        )
                    )
                elif path in (LOGIN, RETURN):
                    code = "identity"
                    result = await call_next(request) if binding else denied(403)
                elif path == "/v2/review":
                    code = "review"
                    if not binding:
                        result = denied(401 if not request.cookies else 403)
                    elif request.headers.get("sec-fetch-site") == "same-origin":
                        result = await call_next(request)
        except Exception:
            result = denied(503)
        result.headers.update(HEADERS)
        print(
            json.dumps(
                dict(
                    time=datetime.now(UTC).isoformat(),
                    route=code,
                    status=result.status_code,
                )
            ),
            flush=True,
        )
        return result

    @app.get("/v2/review")
    def show(request: Request):
        if not binding:
            return denied(403)
        token = request.cookies.get(auth.COOKIE)
        with factory() as db:
            actor = auth.authenticate(db, token, sandbox=False)
            from orchestrail_v2.persistence import models as m

            u = db.get(m.UserRow, user)
            if (
                actor["id"] != user
                or not u
                or u.oidc_subject != os.environ["OT190_SUBJECT"]
                or u.oidc_issuer != os.environ["ORCHESTRAIL_OIDC_ISSUER"]
                or auth.roles(db, actor, "mall-core") != ["INDEPENDENT_SECURITY"]
            ):
                return denied(403)
        with httpx.Client(
            transport=httpx.HTTPTransport(
                uds=str(ROOT / "review-190-private/review.sock")
            ),
            timeout=4,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            res = client.get(
                "http://review/v2/quarantine/" + sample, cookies={auth.COOKIE: token}
            )
        if res.status_code != 200:
            return denied(
                res.status_code if res.status_code in (401, 403, 404) else 503
            )
        data = res.json()
        if (
            data.get("task_id") != task
            or data.get("artifact_id") != sample
            or res.headers.get("cache-control") != "no-store"
            or data.get("status") != "PENDING_REVIEW"
        ):
            return denied(503)
        return Response(res.content, media_type="application/json", headers=HEADERS)

    return app


def configured():
    if os.getenv("OT190_ENABLE") != "approved":
        return portal()
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from orchestrail_v2.persistence import models as m

    if (
        os.environ["ORCHESTRAIL_ENV"] != "production"
        or os.getenv("ORCHESTRAIL_ALLOW_SANDBOX_AUTH") == "true"
        or os.getenv("ORCHESTRAIL_STORAGE_ROLE")
        or os.getenv("QUARANTINE_SECRET_KEY")
        or not (ROOT / "review-190-private/review.sock").is_socket()
    ):
        raise ValueError("invalid portal environment")
    from sqlalchemy.engine import make_url
    from orchestrail_v2.api.drill190 import endpoint

    if not endpoint(
        make_url(os.environ["ORCHESTRAIL_DATABASE_URL"]), "g3-190-2471-receipt"
    ):
        raise ValueError("wrong review database")
    factory = sessionmaker(
        create_engine(os.environ["ORCHESTRAIL_DATABASE_URL"], pool_pre_ping=True)
    )
    task, sample, user = (
        os.environ["OT190_" + k] for k in ("TASK", "SAMPLE", "REVIEWER")
    )
    with factory() as db:
        t = db.get(m.TaskRow, task)
        a = db.get(m.ArtifactRow, sample)
        u = db.get(m.UserRow, user)
        if not (
            t
            and a
            and u
            and t.title == "mn01 G3 190-2471"
            and t.project_id == "mall-core"
            and t.owner_user_id == "wang"
            and t.org_id == a.org_id == u.org_id
            and a.task_id == task
            and a.id == a.object_key
            and a.kind == "TRACE"
            and a.sanitization_status == "QUARANTINED"
            and a.storage_bucket == "evidence-quarantine"
            and u.oidc_subject
            and u.oidc_subject == os.environ["OT190_SUBJECT"]
            and u.oidc_subject.startswith("ot190-review-")
            and u.oidc_issuer == os.environ["ORCHESTRAIL_OIDC_ISSUER"]
            and auth.roles(db, dict(id=user, org_id=u.org_id), "mall-core")
            == ["INDEPENDENT_SECURITY"]
        ):
            raise ValueError("unverified binding")
    return portal((task, sample, user, factory))


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    if sys.argv[1:] == ["init"]:
        import provision

        PRIVATE.mkdir(mode=0o700)
        provision.PRIVATE = PRIVATE
        provision.certificates("mn01 isolated review 190")
    elif sys.argv[1:] == ["serve"]:
        import uvicorn

        uvicorn.run(
            configured(),
            host="127.0.0.1",
            port=19446,
            proxy_headers=False,
            ssl_certfile=str(PRIVATE / "tls.pem"),
            ssl_keyfile=str(PRIVATE / "tls.key"),
            access_log=False,
            log_config=None,
        )
    else:
        raise SystemExit(1)



if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("startup failed") from None
