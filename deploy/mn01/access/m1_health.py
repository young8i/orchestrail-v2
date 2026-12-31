"""Evaluate the restored 0005 HTTP health route without starting consumers or a listener."""

import asyncio
import logging
import os
from pathlib import Path
import resource
import sys
import secrets
import tempfile


def offline(event, args):
    if event in {
        "socket.connect",
        "socket.bind",
        "socket.getaddrinfo",
        "subprocess.Popen",
    }:
        raise RuntimeError


async def check():
    root = Path.cwd()
    sys.addaudithook(offline)
    sys.path.insert(0, str(root / "deploy/mn01/access"))
    import service

    if service.ROOT != root or not sys.flags.isolated:
        return False
    # The restored health routes need no login material or model binding.
    os.environ.update(
        ORCHESTRAIL_ENV="production",
        ORCHESTRAIL_EXECUTION="true",
        ORCHESTRAIL_NODE=service.NODE,
        ORCHESTRAIL_OIDC_CLIENT_ID=service.CLIENT,
        ORCHESTRAIL_OIDC_CLIENT_SECRET=secrets.token_urlsafe(48),
        ORCHESTRAIL_OIDC_STATE_SECRET=secrets.token_urlsafe(48),
        ORCHESTRAIL_OIDC_CALLBACK_URL=service.ORIGIN + service.CALLBACK,
        ORCHESTRAIL_OIDC_ISSUER=service.ISSUER,
    )
    from sqlalchemy import make_url

    url = make_url(service.database("api"))
    if url.host or url.database != "ot196" or url.query["host"] != str(root / "run"):
        return False
    os.environ["ORCHESTRAIL_DATABASE_URL"] = url.update_query_dict(
        {"port": sys.argv[1]}
    ).render_as_string()
    from orchestrail_v2.api.app import app
    import httpx

    with tempfile.TemporaryDirectory(dir=root / "run") as temp:
        issuer = service.issuer_app(
            service.ORIGIN,
            service.ISSUER,
            Path(temp),
            secrets.token_urlsafe(48),
            service.SUBJECT,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=issuer),
            base_url=service.ISSUER,
            trust_env=False,
        ) as oidc:
            metadata = await oidc.get("/.well-known/openid-configuration")
            if (
                metadata.status_code != 200
                or metadata.json()["issuer"] != service.ISSUER
            ):
                return False
    local = service.protect(app, service.ORIGIN)
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=local),
        base_url=service.ORIGIN,
        trust_env=False,
    )
    try:
        response = await client.get("/v2/health")
        return (
            response.status_code == 200
            and response.json()["status"] == "ok"
            and response.json()["real_delivery_enabled"] is False
        )
    finally:
        await client.aclose()
        app.state.engine.dispose()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        ok = asyncio.run(check())
    except BaseException:
        ok = False
    raise SystemExit(int(not ok))
