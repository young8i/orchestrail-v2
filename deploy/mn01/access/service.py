"""Private 196 services. Use -IB and an isolated launchd environment."""

import json
import logging
import os
from pathlib import Path
import sys
import asyncio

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
import injection  # noqa: E402


def secret(name):
    return injection.read(PRIVATE / name)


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
            name="双仓试点 · 默认模拟交付",
            admission=dict(
                {k: {uid: keys} for k in ("write", "deliver", "accept")},
                real_delivery_allowed=False,
            ),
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


def load_business_projects(db, root):
    """Provision registered OIDC accounts only. No bot material enters the database."""
    from orchestrail_v2.infra.gitlab import ProjectGitLab
    from orchestrail_v2.infra.gitlab_transition import named_actor
    from orchestrail_v2.persistence.models import ProjectRoleRow, UserRow
    from sqlalchemy import select
    from m2_registry import definition

    configs = injection.projects(root)
    bindings = ProjectGitLab(configs)
    try:
        with db.begin_nested():
            for key, config in configs.items():
                git = bindings.adapters[key]
                record = definition(config, git)
                # New registrations always start disabled. Changing the private
                # config alone cannot enable a write in the control plane.
                db.add(record)
                db.flush()
                for actor in git.users:
                    user = db.get(UserRow, actor)
                    injection.require(
                        user and user.org_id == git.org and user.oidc_issuer
                        and named_actor(user.oidc_subject) and not db.scalar(
                            select(ProjectRoleRow.role).filter_by(user_id=actor)
                            .where(ProjectRoleRow.role != "DEVELOPER")
                        )
                    )
                    db.add(ProjectRoleRow(user_id=actor, project_id=key, role="DEVELOPER"))
                db.flush()
        return
    except Exception:
        pass
    finally:
        bindings.close()
    raise ValueError("business project registration failed")


def business_project_settings(root):
    """Supply the API process with a directory reference, never credentials."""
    from orchestrail_v2.diagnostics import PrivateDict

    injection.projects(root)
    return PrivateDict(ORCHESTRAIL_GITLAB_PROJECTS_DIR=str(root / "private/infra/projects"))


# The definer cannot log in, alter users or change the project registry. Qualify
# every relation even with a fixed search_path (including temporary schemas).
ROLE_OWNER = "ot196_onboarding"
BUSINESS_USER = r"""
    u.org_id = p.org_id AND u.oidc_issuer <> '' AND u.oidc_subject <> ''
    AND NOT EXISTS (
        SELECT FROM unnest(ARRAY[u.id, u.oidc_subject, u.org_id]) AS field(value)
        WHERE lower(normalize(value, NFKC)) ~
            '(^demo$|^demo[-_]|^mn01-pilot-|[[:space:][:cntrl:]]|(^|[@\\/:])(wang|li|ops|security|audit|manager|admin|developer196|security196|audit196|ops196|device-196)($|[@\\/:]))'
    )"""
ROLE_GUARD = """
    IF current_setting('transaction_isolation') <> 'read committed'
       OR p_project_id IS NULL OR lower(p_project_id) = 'mall-core'
       OR p_project_id !~ '^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$' THEN
        RAISE EXCEPTION 'membership denied' USING ERRCODE = '42501';
    END IF;
    PERFORM pg_advisory_xact_lock(4, hashtext(p_project_id));
"""
ROLE_FUNCTIONS = {
    "grant_onboarded_project_role": (
        ("p_project_id", "p_user_id", "p_role"),
        f"""BEGIN
    {ROLE_GUARD}
    -- A fresh READ COMMITTED snapshot after the lock sees the previous grant
    -- even when the two administrators targeted different projects.
    PERFORM pg_advisory_xact_lock(5, hashtext(p_user_id));
    IF p_role IN ('DEVELOPER', 'INDEPENDENT_SECURITY')
       AND EXISTS (SELECT FROM public.projects p JOIN public.users u ON u.org_id = p.org_id
                   WHERE p.id = p_project_id AND u.id = p_user_id
                     AND p.readiness_status <> 'REVOKED' AND {BUSINESS_USER})
       AND NOT EXISTS (SELECT 1 FROM public.project_roles
                       WHERE user_id = p_user_id AND role <> p_role) THEN
        INSERT INTO public.project_roles (project_id, user_id, role)
            VALUES (p_project_id, p_user_id, p_role) ON CONFLICT DO NOTHING;
    ELSE
        RAISE EXCEPTION 'membership denied' USING ERRCODE = '42501';
    END IF;
END;""",
    ),
    "revoke_onboarded_project_roles": (
        ("p_project_id",),
        f"""BEGIN
    {ROLE_GUARD}
    IF NOT EXISTS (SELECT FROM public.projects WHERE id = p_project_id)
       OR EXISTS (SELECT FROM public.project_roles r JOIN public.projects p ON p.id = r.project_id
                  JOIN public.users u ON u.id = r.user_id
                  WHERE r.project_id = p_project_id AND
                    (r.role NOT IN ('DEVELOPER', 'INDEPENDENT_SECURITY')
                     OR ({BUSINESS_USER}) IS NOT TRUE)) THEN
        RAISE EXCEPTION 'membership denied' USING ERRCODE = '42501';
    END IF;
    DELETE FROM public.project_roles WHERE project_id = p_project_id
        AND role IN ('DEVELOPER', 'INDEPENDENT_SECURITY');
END;""",
    ),
}


def install_onboarding(conn):
    """Run once as owner in the same 0009 provisioning transaction."""
    run = conn.exec_driver_sql
    injection.require(run("SELECT version_num FROM public.alembic_version").scalar_one() == "0009")
    run(f"CREATE ROLE {ROLE_OWNER} NOLOGIN NOINHERIT")
    run(f"GRANT SELECT (id, org_id, readiness_status) ON public.projects TO {ROLE_OWNER}")
    run(f"GRANT SELECT (id, org_id, oidc_issuer, oidc_subject) ON public.users TO {ROLE_OWNER}")
    run(f"GRANT SELECT, INSERT, DELETE ON public.project_roles TO {ROLE_OWNER}")
    for name, (params, body) in ROLE_FUNCTIONS.items():
        declaration = ", ".join(p + " text" for p in params)
        signature = f"public.{name}(" + ", ".join("text" for _ in params) + ")"
        run(f"""CREATE FUNCTION public.{name}({declaration}) RETURNS void LANGUAGE plpgsql
                SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$""" + body + "$fn$")
        run(f"ALTER FUNCTION {signature} OWNER TO {ROLE_OWNER}")
        run(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        run(f"GRANT EXECUTE ON FUNCTION {signature} TO ot196_api")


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
        conn.execute("CREATE ROLE ot196_review LOGIN")
        conn.execute("CREATE DATABASE ot196")
        conn.execute("REVOKE ALL ON DATABASE ot196 FROM PUBLIC")
        conn.execute("GRANT CONNECT ON DATABASE ot196 TO ot196_worker,ot196_api,ot196_review")
    os.environ["ORCHESTRAIL_DATABASE_URL"] = database("owner")
    command.upgrade(Config("alembic.ini"), "head")
    with Session(create_engine(database("owner"))) as db, db.begin():
        from device import registered
        from orchestrail_v2.persistence.models import ProjectRoleRow, UserRow

        project(db, "developer196", SUBJECT, ISSUER)
        for user, role in registered(PRIVATE).values():
            db.add(
                UserRow(
                    id=user,
                    org_id=ORG,
                    name=role,
                    dept="试点",
                    email=user + "@example.invalid",
                    oidc_issuer=ISSUER,
                    oidc_subject=user,
                )
            )
            db.flush()
            db.add(ProjectRoleRow(user_id=user, project_id="mall-core", role=role))
        db.flush()
        from m2_registry import principals, provision_identities

        if enrolled := principals(PRIVATE):
            provision_identities(db, PRIVATE, next(iter(enrolled.values()))["org"])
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
            "REVOKE UPDATE ON node_nonces FROM ot196_worker,ot196_api",
            "REVOKE ALL ON sessions FROM ot196_worker",
            "CREATE UNIQUE INDEX one_role_196 ON project_roles (user_id,project_id)",
            "GRANT SELECT ON sessions,users,projects,project_roles,tasks,artifacts TO ot196_review",
            "GRANT INSERT ON control_audit TO ot196_review",
            # FOR SHARE requires an UPDATE privilege. No actual update may succeed.
            "GRANT UPDATE(id) ON artifacts TO ot196_review",
            """CREATE TRIGGER readonly_review BEFORE UPDATE ON artifacts
               FOR EACH ROW WHEN (current_user = 'ot196_review') EXECUTE FUNCTION freeze_membership()""",
        ):
            db.execute(text(statement))
        install_onboarding(db.connection())


def configure(role):
    injection.clean_environment()
    injection.require(PRIVATE == ROOT / "private" and Path.cwd() == ROOT)
    values = injection.settings(ROOT, role)
    values.update(
        PATH=injection.PATH, ORCHESTRAIL_ENV="production", ORCHESTRAIL_DATABASE_URL=database(injection.DB_ROLE.get(role, role))
    )
    if role == "review":
        os.environ.update(values)
        return
    if role in ("api", "m2-api"):
        values.update(
            ORCHESTRAIL_PUBLIC_ORIGIN=ORIGIN,
            ORCHESTRAIL_OIDC_CLIENT_ID=CLIENT,
            ORCHESTRAIL_OIDC_ISSUER=ISSUER,
            ORCHESTRAIL_OIDC_CA_BUNDLE=injection.read(PRIVATE / "issuer-ca.pem", pem=True),
            ORCHESTRAIL_OIDC_CALLBACK_URL=ORIGIN + CALLBACK,
            ORCHESTRAIL_OIDC_CALLBACK_ALLOWLIST=ORIGIN + CALLBACK,
            ORCHESTRAIL_OIDC_CLIENT_SECRET=secret("client"),
            ORCHESTRAIL_OIDC_STATE_SECRET=secret("state"),
        )
        injection.require(len(values["ORCHESTRAIL_OIDC_STATE_SECRET"]) >= 32)
    import engineer197

    if role in injection.ISOLATED:
        values.update(
            ORCHESTRAIL_EXECUTION="true", ORCHESTRAIL_LAB=str(ROOT / "lab"),
            ORCHESTRAIL_AI_EXECUTOR="cli_agent", ORCHESTRAIL_AI_MODEL="engineer/text-model",
        )
        os.environ.update(values)
        return
    if ROOT == engineer197.APP:
        import direct197
        from orchestrail_v2.ai.drivers import engineer

        if direct197.enabled():
            # Never pass the parent's configuration, identity or proxy variables to the CLI.
            environment = dict(
                PATH="/usr/bin:/bin",
                HOME=str(engineer197.ACCOUNT),
                TMPDIR=str(ROOT / "tmp"),
                LANG="en_US.UTF-8",
                ENGINEER_DISABLE_MEMORY="1",
                ENGINEER_DISABLE_AUTOUPDATE="1",
            )
            fullstack = direct197.fullstack()

            def valid():
                return direct197.enabled() and direct197.fullstack() == fullstack

            binding = direct197.Direct(valid, environment=environment, fullstack=fullstack)
            engineer.bind_native(binding.provider, direct197.permitted)
            from orchestrail_v2.infra import preflight

            preflight.ENGINEER_TRIAL = direct197.FULL_LABEL if fullstack else direct197.LABEL
        else:
            # Revoking the pilot must not silently select another authentication mode.
            engineer.bind_native(lambda *_: None, lambda *_: False)
    values.update(
        ORCHESTRAIL_EXECUTION="true",
        ORCHESTRAIL_NODE=NODE,
        ORCHESTRAIL_LAB=str(ROOT / "lab"),
        ORCHESTRAIL_AI_EXECUTOR="cli_agent",
        ORCHESTRAIL_AI_MODEL="engineer/text-model",
    )
    os.environ.update(values)


def issuer_app(origin, issuer, directory, client_secret, subject):
    from device import Device
    from issuer import create

    return create(
        client_secret,
        directory / "device.pub",
        registration=(issuer, CLIENT, origin + CALLBACK, subject, ORG, "DEVELOPER"),
        device=Device(directory, origin),
    )


def private_object(pairs):
    from orchestrail_v2.diagnostics import PrivateDict

    result = PrivateDict(pairs)
    injection.require(len(result) == len(pairs))
    return result


def denied(request, status=403):
    from uuid import uuid4
    from starlette.responses import JSONResponse
    from orchestrail_v2.api.errors import MESSAGES

    code = request.scope.get("m2_denial", "ADMISSION_BLOCKED" if status == 413 else "ROLE_FORBIDDEN")
    details = {}
    if code == "PROTECTED_PROJECT_IMMUTABLE":
        details["project_id"] = "mall-core"
    if code == "ADMISSION_BLOCKED" and status != 413:
        status, details = 422, {"missing_items": ["project_environment"]}
    return JSONResponse(
        {"error": dict(code=code, message=MESSAGES.get(code, code), details=details,
                       retryable=False, operation_id=uuid4().hex)}, status,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                 "Referrer-Policy": "no-referrer"},
    )


def protect(app, origin):
    from starlette.responses import Response

    if (
        app.state.sandbox
        or app.state.auth_policy["auth_mode"] != "oidc"
    ):
        raise RuntimeError

    app.state.auth_policy["oidc_login_url"] = "/v2/auth/oidc/start?device=mn01"
    wired = bool(
        app.state.pilot or app.state.session_factory.kw.get("info", {}).get("stage_gitlab")
    )

    @app.middleware("http")
    async def restricted(request, call_next):
        if (
            request.headers.getlist("host") != [origin.removeprefix("https://")]
            or request.url.scheme != "https"
            or "x-actor-id" in request.headers
            or request.headers.getlist("sec-fetch-site") not in ([], ["none"], ["same-origin"])
            or len(request.headers.getlist("cookie")) > 1
            or request.headers.getlist("origin") not in ([origin], [])
            or request.method not in ("GET", "HEAD")
            and request.headers.getlist("origin") != [origin]
        ):
            return denied(request)
        path = request.url.path
        if path.startswith(("/v2/auth/login", "/v2/internal")):
            return denied(request)
        if getattr(app.state, "m2", False):
            from m2_registry import IDENTITIES

            if path.startswith("/v2/projects/" + IDENTITIES + "/"):
                return denied(request)
        import direct197

        if (
            (ROOT == direct197.APP or getattr(app.state, "m2", False))
            and request.method not in ("GET", "HEAD")
            and path != "/v2/auth/logout"
            and (getattr(app.state, "m2", False) or not path.startswith("/v2/quarantine/"))
        ):
            try:
                # Bound even chunked requests before the deployment filter
                # decodes JSON. Starlette replays the cached bytes to W-1.
                data = bytearray()
                async for chunk in request.stream():
                    if len(data) + len(chunk) > 128 * 1024:
                        return denied(request, 413)
                    data.extend(chunk)
                request._body = bytes(data)
                if not data:
                    return denied(request)
                body = json.loads(data, object_pairs_hook=private_object)
                if not isinstance(body, dict):
                    return denied(request)
                if getattr(app.state, "m2", False):
                    if not direct197.scoped_write(request, body):
                        return denied(request)
                elif not direct197.permitted_write(request.method, path, body, fullstack=wired):
                    return Response(status_code=403)
                if (
                    not wired
                    and not direct197.enabled()
                    and body.get("action")
                    not in (
                        "CANCEL",
                        "PAUSE",
                        "CLOSE_FAILED",
                        "CLOSE_CANCELLED",
                    )
                ):
                    return Response(status_code=403)
            except (ValueError, RecursionError, TypeError):
                return denied(request)
            finally:
                data.clear()
                body = None
        response = await call_next(request)
        if path == "/v2/health" and ROOT == direct197.APP and not wired and direct197.enabled():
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
    if role == "review":
        configure(role)
        from orchestrail_v2.infra import review

        return review.serve(ORIGIN)
    if role in injection.ISOLATED:
        configure(role)
        from m2_runtime import serve
        return serve(ROOT, role)
    if role not in ("api", "worker", "preflight", "health"):
        raise ValueError
    if role == "health":
        return health()
    configure("worker" if role == "worker" else "api")
    if role == "preflight":
        from orchestrail_v2.infra.preflight import main as check

        sys.argv = ["preflight", "--json"]
        raise SystemExit(check())
    from orchestrail_v2.api.app import app

    if app.state.sandbox or not app.state.execution:
        raise RuntimeError
    from orchestrail_v2.api import engine

    factory = app.state.session_factory
    factory.configure(info={"pilot": app.state.pilot, "stage_gitlab": True})
    if role == "worker":
        from orchestrail_v2.api.worker import serve
        from orchestrail_v2.infra.storage import isolate_worker

        if (
            factory.kw["bind"].url.query.get("host") != str(ROOT / "run")
            or engine.NODE != NODE
            or app.state.pilot is not None
        ):
            raise RuntimeError
        # Reuse the existing single polling workflow, with a dedicated 196 queue.
        isolate_worker()
        return asyncio.run(serve(factory, os.environ["ORCHESTRAIL_TEMPORAL"]))
    if not (getattr(app.state.pilot, "live", False) or getattr(app.state.pilot, "adapters", None)):
        raise RuntimeError
    uvicorn.run(
        protect(app, ORIGIN),
        uds=str(ROOT / "run/api.sock"),
        proxy_headers=True,
        forwarded_allow_ips="*",
        access_log=False,
        log_config=None,
        limit_concurrency=48,
    )


def health():
    import httpx
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from orchestrail_v2.persistence import models as m
    from orchestrail_v2.infra.storage import socket_path

    os.environ["ORCHESTRAIL_REVIEW_SOCKET"] = str(ROOT / "run/review.sock")
    print("review_socket", socket_path().is_socket())
    with Session(create_engine(database("api"))) as db:
        node = db.get(m.Node, NODE)
        print("worker_recent", bool(node and (m.utcnow() - node.heartbeat).total_seconds() < 15))
    with httpx.Client(
        transport=httpx.HTTPTransport(uds=str(ROOT / "run/api.sock")),
        trust_env=False,
    ) as c:
        response = c.get(
            ORIGIN.replace("https://", "http://") + "/v2/health",
            headers={"X-Forwarded-Proto": "https"},
        )
        print("health", response.status_code)


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    logging.captureWarnings(True)
    os.umask(0o077)
    try:
        injection.clean_environment()
        injection.require(Path.cwd() == injection.directory(ROOT))
        injection.directory(PRIVATE)
        os.environ["PATH"] = injection.PATH
        main(sys.argv[1])
    except Exception:
        print("service failed", flush=True)
        raise SystemExit(1) from None
