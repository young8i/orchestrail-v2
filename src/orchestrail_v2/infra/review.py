"""Restricted ASGI service, bound exclusively to a private Unix socket."""

import os
import re
import socket
from contextlib import ExitStack, asynccontextmanager, contextmanager

from fastapi import FastAPI, Request, Response
from sqlalchemy.orm import sessionmaker

from ..api import evidence, lab
from ..api.errors import fail, install_errors
from ..persistence.models import ArtifactRow
from .database import engine_for
from .storage import RESTRICTED, check, identity, restricted, socket_path


@contextmanager
def listener():
    """Bind before handing the socket to ASGI. Uvicorn's --uds can reset its mode."""
    if not restricted():
        raise RuntimeError("review role required")
    identity()
    path = socket_path(binding=True)
    if path.exists():
        socket_path()
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            try:
                probe.connect(str(path))
            except ConnectionRefusedError:
                path.unlink()
            else:
                raise RuntimeError("review already running")
    with socket.socket(socket.AF_UNIX) as sock:
        previous = os.umask(0o177)
        try:
            sock.bind(str(path))
        finally:
            os.umask(previous)
        inode = path.lstat().st_ino
        try:
            path.chmod(0o600)
            socket_path()
            sock.listen(32)
            yield sock
        finally:
            if path.is_socket() and path.lstat().st_ino == inode:
                path.unlink()


def create(*, origin=None, lifespan=None):
    if (
        not restricted()
        or not os.getenv("ORCHESTRAIL_MINIO")
        or os.getenv("ORCHESTRAIL_ALLOW_SANDBOX_AUTH") == "true"
    ):
        raise RuntimeError("review role required")
    identity()
    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False, lifespan=lifespan
    )
    app.state.sandbox = False
    app.state.session_factory = sessionmaker(
        engine_for(os.environ["ORCHESTRAIL_DATABASE_URL"], pool_pre_ping=True)
    )
    install_errors(app)
    app.get("/v2/quarantine/{artifact_id}")(evidence.quarantine)

    @app.middleware("http")
    async def routes(request, call_next):
        path = request.url.path
        internal = (
            request.method == "GET"
            and path == "/check"
            or request.method == "PUT"
            and re.fullmatch("/ingest/[a-f0-9]{32}", path)
            or request.method == "DELETE"
            and re.fullmatch("/replaced/[a-f0-9]{32}", path)
        )
        host = request.headers.getlist("host")
        if "x-actor-id" in request.headers or request.scope["raw_path"] != path.encode():
            return Response(status_code=403)
        if internal:
            if host != ["review"] or request.url.query or "cookie" in request.headers:
                return Response(status_code=403)
        elif (
            request.method != "GET"
            or not re.fullmatch("/v2/quarantine/[a-f0-9]{32}", path)
            or request.url.query not in ("", "copy=0", "copy=false")
            or "authorization" in request.headers
            or len(request.headers.getlist("cookie")) > 1
            or (
                origin
                and (
                    host != [origin.removeprefix("https://")]
                    or request.url.scheme != "https"
                    or request.headers.getlist("origin") not in ([], [origin])
                    or request.headers.getlist("sec-fetch-site")
                    not in ([], ["none"], ["same-origin"])
                )
            )
        ):
            return Response(status_code=403, headers={"Cache-Control": "no-store"})
        return await call_next(request)

    @app.get("/check")
    def probe():
        try:
            ready = check()
        except Exception:
            ready = False
        return Response(status_code=204 if ready else 503)

    @app.put("/ingest/{key}")
    async def ingest(key: str, request: Request):
        body = await request.body()
        if not body or len(body) > 8 * 1024 * 1024:
            fail(422)
        with app.state.session_factory() as db:
            if db.get(ArtifactRow, key):
                fail(409)
        lab.blob(RESTRICTED, key, body)
        return Response(status_code=204)

    @app.delete("/replaced/{key}")
    def remove(key: str):
        with app.state.session_factory() as db:
            row = db.get(ArtifactRow, key)
            if (
                not row
                or row.object_key != key
                or row.storage_bucket != RESTRICTED
                or row.sanitization_status != "REPLACED"
            ):
                fail(403)
            lab.blob(RESTRICTED, key, delete=True)
        return Response(status_code=204)

    return app


def serve(origin):
    import uvicorn

    # Uvicorn re-raises SIGTERM after ASGI shutdown. Unlink before that,
    # and also handle startup failures before the lifespan is entered.
    with ExitStack() as stack:

        @asynccontextmanager
        async def lifespan(app):
            try:
                yield
            finally:
                stack.close()

        app = create(origin=origin, lifespan=lifespan)
        stack.callback(app.state.session_factory.kw["bind"].dispose)
        sock = stack.enter_context(listener())
        config = uvicorn.Config(
            app,
            access_log=False,
            log_config=None,
            proxy_headers=True,
            forwarded_allow_ips="*",
            limit_concurrency=32,
        )
        uvicorn.Server(config).run(sockets=[sock])
