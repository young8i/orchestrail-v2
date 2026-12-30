"""Run `python -m orchestrail_v2.node relay` or `python -m orchestrail_v2.node worker`.

Both roles use a migrated PG database and a Temporal namespace. Use a private
internal listener for the control API. Per-node settings are documented in
deploy/execution-node.md. This process never starts the public API.
"""

import asyncio
import os

from sqlalchemy.orm import sessionmaker

from ..diagnostics import ArgumentParser
from ..infra import storage
from ..infra.database import engine_for
from . import registry


def main():
    parser = ArgumentParser(prog="node")
    parser.add_argument("role", choices=["relay", "worker"])
    role = parser.parse_args().role
    if (
        registry.mode() != "TEMPORAL"
        or os.getenv("ORCHESTRAIL_EXECUTION") != "true"
        or not os.environ["ORCHESTRAIL_DATABASE_URL"].startswith(
            "postgresql+psycopg://"
        )
        or not os.environ["ORCHESTRAIL_TEMPORAL"]
        or storage.restricted()
    ):
        raise SystemExit(
            "Independent execution requires PostgreSQL, Temporal and normal storage"
        )
    if os.getenv("ORCHESTRAIL_MINIO"):
        storage.isolate_worker()
    if role == "worker":
        from .service import serve

        if not all(
            os.getenv("ORCHESTRAIL_" + k) for k in ("NODE", "LAB", "DOCKER_IMAGE")
        ) or any(
            k.startswith(("ORCHESTRAIL_GITLAB_", "ORCHESTRAIL_OIDC_"))
            for k in os.environ
        ):
            raise SystemExit("Check worker identity and runtime isolation")
    else:
        from .temporal import relay as serve

    engine = engine_for(os.environ["ORCHESTRAIL_DATABASE_URL"], pool_pre_ping=True)
    factory = sessionmaker(
        engine, expire_on_commit=False, info={"stage_gitlab": True, "pilot": None}
    )
    try:
        asyncio.run(serve(factory, os.environ["ORCHESTRAIL_TEMPORAL"]))
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("worker failed") from None
