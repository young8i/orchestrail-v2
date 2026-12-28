"""Explicit single-run entry point. Never launch from the shared worker service."""

import asyncio
import os
from pathlib import Path
import sys

from sqlalchemy.engine import make_url
from orchestrail_v2.api import drill190
from orchestrail_v2.ai.port import mode
from bootstrap190 import ROOT, TARGET, eligible


def main():
    env = os.environ
    if (
        sys.argv[1:] != ["claim"]
        or env.get("OT190_ENABLE") != "approved"
        or env.get("ORCHESTRAIL_ENV") != "production"
        or env.get("ORCHESTRAIL_ALLOW_SANDBOX_AUTH") == "true"
        or env.get("ORCHESTRAIL_EXECUTION") != "true"
        or env.get("ORCHESTRAIL_TEMPORAL") != "127.0.0.1:17233"
        or env.get("ORCHESTRAIL_TEMPORAL_NAMESPACE", "default") != "default"
        or env.get("ORCHESTRAIL_TEMPORAL_TASK_QUEUE") != TARGET
        or env.get("ORCHESTRAIL_NODE") != TARGET
        or Path(env["ORCHESTRAIL_LAB"]).resolve() != ROOT / "isolated-190" / TARGET
        or make_url(env["ORCHESTRAIL_DATABASE_URL"]).username != "ot190_worker"
        or not drill190.endpoint(make_url(env["ORCHESTRAIL_DATABASE_URL"]), TARGET)
        or mode() != "deterministic"
    ):
        raise ValueError("invalid deployment")
    from orchestrail_v2.api.app import app
    from orchestrail_v2.api.worker import serve
    from orchestrail_v2.persistence import models as m

    factory = app.state.session_factory
    with factory() as db:
        u = db.get(m.UserRow, "wang")
        if not (
            u
            and u.oidc_subject
            and u.oidc_issuer
            and eligible(db, dict(id=u.id, org_id=u.org_id))
        ):
            raise ValueError("binding required")
    if drill190.submitted(factory, TARGET) is None:
        return
    asyncio.run(serve(factory, env["ORCHESTRAIL_TEMPORAL"]))


if __name__ == "__main__":
    import logging
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    try:
        main()
    except Exception:
        raise SystemExit("claim refused")
