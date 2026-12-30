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
    from orchestrail_v2.persistence.models import ProjectRow, ProjectRoleRow, UserRow
    from orchestrail_v2.runner.profile import profile
    from orchestrail_v2.workspace import registry

    configs = injection.projects(root)
    bindings = ProjectGitLab(configs)
    try:
        with db.begin_nested():
            for key, config in configs.items():
                git = bindings.adapters[key]
                admission = dict(config["admission"])
                injection.require(set(admission) <= {
                    "preview_mode", "command_profile", "read_allowed", "write",
                    "deliver", "accept", "preview", "report",
                })
                admission["transport_policy"] = git.policy
                if git.policy == registry.HTTP:
                    admission["controlled_http_origin"] = git.base
                record = ProjectRow(
                    id=key, org_id=git.org, name=config["name"],
                    policy_version=registry.identifier(config["policy_version"]),
                    repos_json="[]", checks_json="[]", admission=admission,
                )
                record.register_repositories([
                    dict(
                        repo_key=r["repo_key"], display_name=r.get("display_name", r["repo_key"]),
                        remote_origin=git.base, project_path=r["project_path"],
                        gitlab_project_id=r["gitlab_project_id"],
                        default_target_branch=r["target_branch"], node_selector=r["node_selector"],
                        repo_role=r.get("repo_role", "MODIFIABLE"), workspace_kind=registry.REAL,
                        baseline=r.get("baseline"),
                    )
                    for r in config["repos"]
                ])
                injection.require(git.matches(record) and profile(record))
                for action in ("write", "deliver", "accept"):
                    rights = admission.get(action, {})
                    injection.require(rights.keys() <= git.users.keys())
                    for keys in rights.values():
                        injection.require(isinstance(keys, list) and all(
                            record.repositories[k].modifiable for k in keys
                        ))
                # New registrations always start disabled. Changing the private
                # config alone cannot enable a write in the control plane.
                db.add(record)
                db.flush()
                for actor in git.users:
                    user = db.get(UserRow, actor)
                    injection.require(
                        user and user.org_id == git.org and user.oidc_issuer
                        and named_actor(user.oidc_subject)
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
            "CREATE UNIQUE INDEX one_role_196 ON project_roles (user_id,project_id)",
            "GRANT SELECT ON sessions,users,projects,project_roles,tasks,artifacts TO ot196_review",
            "GRANT INSERT ON control_audit TO ot196_review",
            # FOR SHARE requires an UPDATE privilege. No actual update may succeed.
            "GRANT UPDATE(id) ON artifacts TO ot196_review",
            """CREATE TRIGGER readonly_review BEFORE UPDATE ON artifacts
               FOR EACH ROW WHEN (current_user = 'ot196_review') EXECUTE FUNCTION freeze_membership()""",
        ):
            db.execute(text(statement))


def configure(role):
    injection.clean_environment()
    injection.require(PRIVATE == ROOT / "private" and Path.cwd() == ROOT)
    values = injection.settings(ROOT, role)
    values.update(
        PATH=injection.PATH, ORCHESTRAIL_ENV="production", ORCHESTRAIL_DATABASE_URL=database(role)
    )
    if role == "review":
        os.environ.update(values)
        return
    if role == "api":
        values.update(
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
            return Response(status_code=403)
        path = request.url.path
        if path.startswith("/v2/auth/login"):
            return Response(status_code=403)
        import direct197

        if (
            ROOT == direct197.APP
            and request.method not in ("GET", "HEAD")
            and path != "/v2/auth/logout"
            and not path.startswith("/v2/quarantine/")
        ):
            try:
                from orchestrail_v2.ai.drivers.live import unique

                body = json.loads(await request.body(), object_pairs_hook=unique)
                if not direct197.permitted_write(request.method, path, body, fullstack=wired):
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
                return Response(status_code=403)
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
    if not getattr(app.state.pilot, "live", False):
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
