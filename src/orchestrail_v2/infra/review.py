"""Restricted ASGI service, bound exclusively to a private Unix socket."""

import os
from fastapi import FastAPI, Request, Response
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from ..api import evidence, lab
from ..api.errors import install_errors, fail
from ..persistence.models import ArtifactRow
from .storage import check, restricted, RESTRICTED


def create():
    if not restricted() or not os.getenv("ORCHESTRAIL_MINIO"):
        raise RuntimeError("review role required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sandbox = False
    app.state.session_factory = sessionmaker(
        create_engine(os.environ["ORCHESTRAIL_DATABASE_URL"], pool_pre_ping=True)
    )
    install_errors(app)
    app.get("/v2/quarantine/{artifact_id}")(evidence.quarantine)

    @app.get("/check")
    def probe():
        return Response(status_code=204 if check() else 503)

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
