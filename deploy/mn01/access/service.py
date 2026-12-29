"""Private 196 services. Use -IB. Only the opted-in trial worker needs the native user environment."""

import json
import logging
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIVATE = ROOT / "private"
ORIGIN = "https://10.68.30.30:28443"
ISSUER = "https://127.0.0.1:28003"
NODE = "mn01-196"
SUBJECT = "device-196"
ORG = "demo-196"
CLIENT = "ot196"
CALLBACK = "/v2/auth/oidc/callback"
sys.path[:0] = [str(HERE), str(HERE.parent), str(ROOT / "src")]


def secret(name):
    path = PRIVATE / name
    if (
        path.is_symlink()
        or path.stat().st_mode & 0o077
        or path.stat().st_uid != os.getuid()
    ):
        raise ValueError
    return path.read_text().strip()


def database(role):
    from sqlalchemy import URL

    return URL.create(
        "postgresql+psycopg",
        username="ot196_" + role,
        database="ot196",
        query={"host": str(ROOT / "run"), "port": "28446"},
    ).render_as_string()


def project(db, uid, subject, issuer):
    from orchestrail_v2.persistence.models import ProjectRow, UserRow, ProjectRoleRow

    keys = ["order-api", "shop-web"]
    db.add(
        ProjectRow(
            id="mall-core",
            org_id=ORG,
            name="双仓演示 · 仅模拟交付",
            admission={k: {uid: keys} for k in ("write", "deliver", "accept")},
            policy_version="policy-196",
            repos_json=json.dumps(
                [
                    dict(
                        repo_key=k,
                        baseline=f"sandbox-{k}-1",
                        target_branch="main",
                        node=NODE,
                        status="READY",
                    )
                    for k in keys
                ]
            ),
            checks_json=json.dumps(
                [
                    dict(
                        name="跨仓接口契约静态校验",
                        key="contract_check",
                        kind="PROJECT_OPTIONAL",
                        enabled=True,
                    )
                ]
            ),
        )
    )
    db.add(
        UserRow(
            id=uid,
            org_id=ORG,
            name="双仓开发者",
            dept="试点",
            email=uid + "@example.invalid",
            oidc_issuer=issuer,
            oidc_subject=subject,
        )
    )
    db.flush()
    db.add(ProjectRoleRow(user_id=uid, project_id="mall-core", role="DEVELOPER"))


def provision():
    import psycopg
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from alembic import command
    from alembic.config import Config

    with psycopg.connect(
        host=str(ROOT / "run"),
        port=28446,
        user="ot196_owner",
        dbname="postgres",
        autocommit=True,
    ) as conn:
        if conn.execute("SHOW data_directory").fetchone()[0] != str(ROOT / "data"):
            raise RuntimeError
        conn.execute("CREATE ROLE ot196_worker LOGIN")
        conn.execute("CREATE ROLE ot196_api LOGIN")
        conn.execute("CREATE DATABASE ot196")
        conn.execute("REVOKE ALL ON DATABASE ot196 FROM PUBLIC")
        conn.execute("GRANT CONNECT ON DATABASE ot196 TO ot196_worker,ot196_api")
    os.environ["ORCHESTRAIL_DATABASE_URL"] = database("owner")
    command.upgrade(Config("alembic.ini"), "head")
    with Session(create_engine(database("owner"))) as db, db.begin():
        project(db, "developer196", SUBJECT, ISSUER)
        db.flush()
        for statement in (
            "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO ot196_worker,ot196_api",
            "GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO ot196_worker,ot196_api",
            "REVOKE INSERT,UPDATE,DELETE ON users,project_roles,alembic_version FROM ot196_worker,ot196_api",
            "GRANT UPDATE(user_id) ON project_roles TO ot196_worker,ot196_api",
            """CREATE FUNCTION freeze_membership() RETURNS trigger LANGUAGE plpgsql AS
               $$ BEGIN RAISE EXCEPTION 'immutable'; END; $$""",
            """CREATE TRIGGER readonly_roles BEFORE UPDATE ON project_roles
               FOR EACH ROW EXECUTE FUNCTION freeze_membership()""",
            "REVOKE DELETE,UPDATE ON control_audit FROM ot196_worker,ot196_api",
            "REVOKE ALL ON sessions FROM ot196_worker",
        ):
            db.execute(text(statement))


def configure(role):
    # This identity belongs exclusively to the owner's isolated installation.
    # An unrelated checkout, test stack or local shell must never inherit it.
    import engineer197

    if ROOT == engineer197.APP and Path.cwd() == ROOT:
        import direct197
        from orchestrail_v2.ai.drivers import engineer

        if direct197.enabled():
            # Capture the native user environment before configuring app secrets.
            # Never give database settings, OIDC credentials or app flags to the CLI.
            if role == "worker" and Path.home() != engineer197.ACCOUNT:
                raise RuntimeError
            environment = dict(
                os.environ,
                HOME=str(engineer197.ACCOUNT),
                ENGINEER_DISABLE_MEMORY="1",
                ENGINEER_DISABLE_AUTOUPDATE="1",
            )
            binding = direct197.Direct(direct197.enabled, environment=environment)
            engineer.bind_native(binding.provider, direct197.permitted)
            from orchestrail_v2.infra import preflight

            preflight.ENGINEER_TRIAL = direct197.LABEL
        else:
            # Revoking the pilot must not silently select another authentication mode.
            engineer.bind_native(lambda *_: None, lambda *_: False)
    os.environ.update(
        ORCHESTRAIL_ENV="production",
        ORCHESTRAIL_EXECUTION="true",
        ORCHESTRAIL_NODE=NODE,
        ORCHESTRAIL_LAB=str(ROOT / "lab"),
        ORCHESTRAIL_DATABASE_URL=database(role),
        ORCHESTRAIL_AI_EXECUTOR="cli_agent",
        ORCHESTRAIL_AI_MODEL="engineer/text-model",
    )
    if role == "api":
        os.environ.update(
            ORCHESTRAIL_OIDC_CLIENT_ID=CLIENT,
            ORCHESTRAIL_OIDC_ISSUER=ISSUER,
            ORCHESTRAIL_OIDC_CA_BUNDLE=str(PRIVATE / "issuer-ca.pem"),
            ORCHESTRAIL_OIDC_CALLBACK_URL=ORIGIN + CALLBACK,
            ORCHESTRAIL_OIDC_CALLBACK_ALLOWLIST=ORIGIN + CALLBACK,
            ORCHESTRAIL_OIDC_CLIENT_SECRET=secret("client"),
            ORCHESTRAIL_OIDC_STATE_SECRET=secret("state"),
        )


def issuer_app(origin, issuer, directory, client_secret, subject):
    from device import Device
    from issuer import create

    return create(
        client_secret,
        directory / "device.pub",
        registration=(issuer, CLIENT, origin + CALLBACK, subject, ORG, "DEVELOPER"),
        device=Device(directory, origin),
    )


def protect(app, origin):
    from starlette.responses import Response

    if (
        app.state.sandbox
        or app.state.pilot
        or app.state.auth_policy["auth_mode"] != "oidc"
    ):
        raise RuntimeError

    app.state.auth_policy["oidc_login_url"] = "/v2/auth/oidc/start?device=mn01"

    @app.middleware("http")
    async def restricted(request, call_next):
        if (
            request.headers.getlist("host") != [origin.removeprefix("https://")]
            or request.url.scheme != "https"
            or request.headers.get("x-actor-id")
            or request.headers.get("sec-fetch-site") in ("cross-site", "same-site")
            or request.headers.getlist("origin") not in ([origin], [])
            or request.method not in ("GET", "HEAD")
            and request.headers.getlist("origin") != [origin]
        ):
            return Response(status_code=403)
        path = request.url.path
        if (
            path.startswith(("/v2/quarantine", "/v2/auth/login"))
            or "/deliveries/" in path
            and not path.endswith("/deliveries/simulate")
        ):
            return Response(status_code=403)
        import direct197

        if (
            ROOT == direct197.APP
            and request.method not in ("GET", "HEAD")
            and path != "/v2/auth/logout"
        ):
            try:
                from orchestrail_v2.ai.drivers.live import unique

                body = json.loads(await request.body(), object_pairs_hook=unique)
                if not direct197.permitted_write(request.method, path, body):
                    return Response(status_code=403)
                if not direct197.enabled() and body.get("action") not in (
                    "CANCEL",
                    "PAUSE",
                    "CLOSE_FAILED",
                    "CLOSE_CANCELLED",
                ):
                    return Response(status_code=403)
            except (ValueError, RecursionError, TypeError):
                return Response(status_code=403)
        response = await call_next(request)
        if path == "/v2/health" and ROOT == direct197.APP and direct197.enabled():
            response.headers["X-Orchestrail-Demo"] = "mn01-direct-197"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    return app


def main(role):
    import uvicorn

    if role == "provision":
        return provision()
    if role == "issuer":
        app = issuer_app(ORIGIN, ISSUER, PRIVATE, secret("client"), SUBJECT)
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=28003,
            ssl_certfile=str(PRIVATE / "issuer.pem"),
            ssl_keyfile=str(PRIVATE / "issuer.key"),
            proxy_headers=False,
            access_log=False,
            log_config=None,
        )
        return
    if role not in ("api", "worker", "preflight", "health"):
        raise ValueError
    configure("worker" if role == "worker" else "api")
    if role == "preflight":
        from orchestrail_v2.infra.preflight import main as check

        sys.argv = ["preflight", "--json"]
        raise SystemExit(check())
    from orchestrail_v2.api.app import app

    if app.state.pilot or app.state.sandbox or not app.state.execution:
        raise RuntimeError
    from orchestrail_v2.api import engine

    factory = app.state.session_factory
    if role == "worker":
        # Dedicated local consumer only. No Temporal connection, no shared queue.
        if (
            factory.kw["bind"].url.query.get("host") != str(ROOT / "run")
            or engine.NODE != NODE
        ):
            raise RuntimeError
        while True:
            engine.tick(factory)
            time.sleep(2)
    if role == "health":
        import httpx
        from orchestrail_v2.persistence import models as m

        with factory() as db:
            node = db.get(m.Node, NODE)
            print(
                "worker_recent",
                bool(node and (m.utcnow() - node.heartbeat).total_seconds() < 15),
            )
        with httpx.Client(
            transport=httpx.HTTPTransport(uds=str(ROOT / "run/api.sock")),
            trust_env=False,
        ) as c:
            response = c.get(
                ORIGIN.replace("https://", "http://") + "/v2/health",
                headers={"X-Forwarded-Proto": "https"},
            )
            print("health", response.status_code)
        return
    uvicorn.run(
        protect(app, ORIGIN),
        uds=str(ROOT / "run/api.sock"),
        proxy_headers=True,
        forwarded_allow_ips="*",
        access_log=False,
        log_config=None,
        limit_concurrency=48,
    )


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    try:
        if (
            Path.cwd() != ROOT
            or ROOT.stat().st_mode & 0o077
            or any(
                k.startswith(("ORCHESTRAIL_", "PG", "OT190_", "CLEAN_"))
                for k in os.environ
            )
        ):
            raise RuntimeError
        main(sys.argv[1])
    except Exception as exc:
        import traceback

        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-5:]
            ],
            flush=True,
        )
        raise SystemExit(1)
