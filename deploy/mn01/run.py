"""One role per process, with explicit service-specific injection and no access logs."""

import logging
import os
from pathlib import Path
import resource
import stat
import sys

from issuer import APP, ISSUER, CLIENT, CALLBACK, create

HERE = Path(__file__).resolve().parent
PILOT = HERE.parents[2] / "pilot-9e8760afe0c2"
PRIVATE = PILOT / "owner-188/private"


def read(path):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_uid != os.getuid()
    ):
        raise ValueError("invalid injection")
    return path.read_text().strip()


def configure(role):
    env = os.environ
    if role == "issuer":
        return
    review = role == "review"
    base = PILOT / "inject"
    user = "review" if review else "ot188_" + role
    password = read(base / "review" if review else PRIVATE / role)
    env["ORCHESTRAIL_DATABASE_URL"] = (
        f"postgresql+psycopg://{user}:{password}@127.0.0.1:15432/orchestrail"
    )
    env.update(
        ORCHESTRAIL_MINIO="127.0.0.1:19000",
        ORCHESTRAIL_MINIO_TLS="false",
        ORCHESTRAIL_REVIEW_SOCKET=str(PRIVATE / "review.sock"),
    )
    bucket = "quarantine" if review else "clean"
    for suffix in ("ACCESS_KEY", "SECRET_KEY"):
        key = bucket.upper() + "_" + suffix
        env[key] = read(base / bucket / key)
    if review:
        env["ORCHESTRAIL_STORAGE_ROLE"] = "review"
        return
    env.update(
        ORCHESTRAIL_ENV="production",
        ORCHESTRAIL_EXECUTION="true",
        ORCHESTRAIL_AI_EXECUTOR="deterministic",
        ORCHESTRAIL_LAB=str(PILOT / "owner-188/lab"),
        ORCHESTRAIL_DOCKER_IMAGE="sha256:413bab3bc2e1bc14f71d29c71d145ea22d68feec25963f766508908417faec71",
        ORCHESTRAIL_TEMPORAL="127.0.0.1:17233",
        ORCHESTRAIL_TEMPORAL_NAMESPACE="default",
        ORCHESTRAIL_TEMPORAL_TASK_QUEUE="mn01-188-runner-sh-02",
        ORCHESTRAIL_GITLAB_BASE_URL="https://127.0.0.1:19443",
        ORCHESTRAIL_GITLAB_CA_BUNDLE=str(PILOT / "gitlab/config/ssl/127.0.0.1.crt"),
        ORCHESTRAIL_MN01_ADMIN_CHECK="statistics-403",
    )
    for name in ("PROJECTS", "USERS", "TOKEN_ORDER_API", "TOKEN_SHOP_WEB"):
        key = "ORCHESTRAIL_GITLAB_" + name
        env[key] = read(PILOT / "gitlab/inject" / key)
    for suffix in ("ORDER_API", "SHOP_WEB"):
        key = "ORCHESTRAIL_GITLAB_OBSERVER_" + suffix
        env[key] = read(PILOT / "gitlab/observe-190" / key)
    if role == "api":
        env.update(
            ORCHESTRAIL_OIDC_ISSUER=ISSUER,
            ORCHESTRAIL_OIDC_CLIENT_ID=CLIENT,
            ORCHESTRAIL_OIDC_CALLBACK_URL=CALLBACK,
            ORCHESTRAIL_OIDC_CA_BUNDLE=str(PRIVATE / "ca.pem"),
            ORCHESTRAIL_OIDC_STATE_SECRET=read(PRIVATE / "state"),
            ORCHESTRAIL_OIDC_CLIENT_SECRET=read(PRIVATE / "client"),
        )


def control():
    from fastapi.responses import FileResponse, Response
    from orchestrail_v2.api.app import app

    if (
        app.state.sandbox
        or not app.state.pilot.live
        or app.state.auth_policy["auth_mode"] != "oidc"
    ):
        raise RuntimeError("invalid pilot settings")

    @app.middleware("http")
    async def restrict(request, call_next):
        if request.headers.get("host") != "127.0.0.1:19444" or request.url.scheme != "https":
            return Response(status_code=400)
        if request.method not in ("GET", "HEAD") and request.headers.get("origin") != APP:
            return Response(status_code=403)
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        return response

    @app.get("/")
    def page():
        return FileResponse(HERE / "pilot.html")

    @app.get("/pilot.js")
    def script():
        return FileResponse(HERE / "pilot.js", media_type="text/javascript")

    return app


def main(role):
    import uvicorn

    if role not in ("worker", "review", "api", "issuer"):
        raise ValueError()
    configure(role)
    if role == "worker":
        from orchestrail_v2.api.worker import main as worker

        worker()
        return
    if role == "review":
        from orchestrail_v2.infra.review import create as review

        app = review()
        options = dict(uds=os.environ["ORCHESTRAIL_REVIEW_SOCKET"])
    else:
        app = (
            control() if role == "api" else create(read(PRIVATE / "client"), PRIVATE / "owner.pub")
        )
        options = dict(
            host="127.0.0.1",
            port=19444 if role == "api" else 19445,
            ssl_certfile=str(PRIVATE / "tls.pem"),
            ssl_keyfile=str(PRIVATE / "tls.key"),
        )
    uvicorn.run(app, **options, access_log=False, log_config=None, proxy_headers=False)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    try:
        main(sys.argv[1])
    except Exception as exc:
        import traceback

        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-4:]
            ],
            flush=True,
        )
        raise SystemExit(1)
