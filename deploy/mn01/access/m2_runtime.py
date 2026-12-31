"""M-2 processes. No browser session on the control port and no GitLab client on a node."""

import asyncio
import os
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from sqlalchemy.orm import sessionmaker
import uvicorn

import injection
from injection import require
from orchestrail_v2.infra.database import engine_for
from orchestrail_v2.node import auth, registry


def control_app(factory, node):
    from orchestrail_v2.api.errors import install_errors
    from orchestrail_v2.node import routes

    app = FastAPI(
        openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False
    )
    app.state.session_factory = factory
    install_errors(app)
    app.include_router(routes.router)

    @app.middleware("http")
    async def only_nodes(request: Request, call_next):
        if (
            request.method != "POST"
            or request.url.path
            not in {
                "/v2/internal/nodes/register",
                "/v2/internal/nodes/heartbeat",
                "/v2/internal/nodes/" + node + "/heartbeat",
            }
            or request.headers.getlist("x-node-id") != [node]
        ):
            return Response(status_code=403)
        return await call_next(request)

    return app


class Scope:
    def __init__(self, root, role):
        self.root, self.role = root, role
        self.node = os.environ["ORCHESTRAIL_NODE"]
        self.namespace = injection.NAMESPACE
        self.org = auth.trust(self.node)["org_id"]
        require(registry.mode() == "TEMPORAL")
        require(os.environ["ORCHESTRAIL_TEMPORAL_NAMESPACE"] == self.namespace)
        require(
            os.environ["ORCHESTRAIL_TEMPORAL_TASK_QUEUE"] == registry.queue(self.node)
        )
        self.configs = None
        if role in ("relay", "m2-api"):
            from m2_registry import checked

            self.configs = checked(root)

    def running(self):
        return not any(
            os.path.lexists(self.root / "run" / flag)
            for flag in ("m1.frozen", "m2.stopped")
        )

    def administrator(self, db, actor):
        from m2_registry import principals, verify_user
        from orchestrail_v2.api.auth import roles

        principal = principals(self.root / "private").get(actor["id"])
        return bool(
            self.role == "m2-api" and self.running()
            and principal and principal["org"] == actor["org_id"] == self.org
            and principal["role"] == "PLATFORM_ADMIN"
            and roles(db, actor) == ["PLATFORM_ADMIN"] and verify_user(db, principal)
        )

    def matches(self, task, project, run, revision):
        return (
            self.running()
            and run.dispatch_mode == "TEMPORAL"
            and self.namespace == run.temporal_namespace
            and run.node_id == self.node
            and run.id == task.active_run_id
            and task.id == run.task_id == revision.task_id
            and revision.id == task.current_revision_id == run.revision_id
            and task.org_id == project.org_id == self.org
            and task.project_id == project.id != "mall-core"
            and registry.project_node(project) == self.node
            and revision.delivery_mode == "SIMULATION"
            and project.admission.get("real_delivery_allowed") is False
            and project.admission.get("read_allowed") is True
            and project.readiness_status == "READY"
        )

    def can_dispatch(self, db, task, project, run, revision, command):
        from m2_engineer import granted
        from orchestrail_v2.persistence.models import UserRow

        if command in ("PLAN", "DEVELOP", "REVIEW"):
            try:
                user = db.get(UserRow, task.owner_user_id)
                granted(
                    self.root,
                    db,
                    task,
                    project,
                    run,
                    revision,
                    user,
                    "DEV" if command == "DEVELOP" else command,
                )
            except Exception:
                return False
        return True

    def allowed(self, db, actor, project, role):
        from m2_registry import principals, same, validate, verify_user
        from orchestrail_v2.api.auth import roles
        from orchestrail_v2.infra.gitlab import for_project

        try:
            if not self.running() or not project or actor["org_id"] != project.org_id:
                return False
            if role not in ("DEVELOPER", "INDEPENDENT_SECURITY"):
                return False
            db.info["pilot"].refresh(self)
            uid = actor["id"]
            if (
                roles(db, actor, project.id) != [role]
                or project.readiness_status != "READY"
            ):
                return False
            if project.id == "mall-core":
                return False  # Demo execution has its own process and queue.
            row = principals(self.root / "private")[uid]
            config = self.configs[project.id]
            return bool(
                row["role"] == role
                and row["org"] == self.org
                and registry.project_node(project) == self.node
                and verify_user(db, row)
                and (role != "DEVELOPER" or uid in config["users"])
                and injection.projects(self.root) == self.configs
                and same(project, validate(config))
                and for_project(project, db.info["pilot"])
            )
        except Exception:
            return False


def renew_checkout(root, db, ask):
    """Explicit local control-plane renewal after a pause without a new outbox command."""
    from orchestrail_v2.api.control import gate, locked_roles
    from orchestrail_v2.delivery.builtin_gitlab import reject_proxy
    from orchestrail_v2.infra.gitlab import ProjectGitLab
    from orchestrail_v2.persistence import models as m
    from orchestrail_v2.workspace import staging

    org, project, task, run = (
        ask("复核 " + field + " ") for field in ("org", "project", "task", "run")
    )
    owner = ask("本人平台 ID ")
    require(ask("核准逐仓只读复核并按冻结基线或受控提交延续，输入 RENEW ") == "RENEW")
    reject_proxy()
    settings = injection.settings(root, "relay")
    settings["ORCHESTRAIL_LAB"] = str(injection.directory(root / "lab"))
    before = {k: os.getenv(k) for k in settings}
    try:
        os.environ.update(settings)
        scope = Scope(root, "relay")
        require(scope.running() and scope.org == org)
        gate(db, org)
        p = db.get(m.ProjectRow, project, with_for_update={"read": True})
        t = db.get(m.TaskRow, task, with_for_update=True)
        r = db.get(m.TaskRunRow, run, with_for_update=True)
        v = db.get(m.TaskRevisionRow, r.revision_id, with_for_update={"read": True})
        require(t.owner_user_id == owner and scope.matches(t, p, r, v))
        require(locked_roles(db, dict(id=owner, org_id=org), project) == {"DEVELOPER"})
        execution = db.get(m.Execution, run, with_for_update=True)
        command = "PLAN" if r.status == "PLANNING" else "DEVELOP"
        if execution and execution.phase in ("REVIEW", "PREFLIGHT"):
            command = "REVIEW"
        pilot = ProjectGitLab({project: scope.configs[project]})
        try:
            db.info.update(scope=scope, pilot=pilot)
            if execution and execution.data["commits"]:
                from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                    Ed25519PrivateKey,
                )
                from m1_files import read

                # A distinct signing key never enters launchd settings or the worker.
                signer = Ed25519PrivateKey.from_private_bytes(
                    read(root / "private/infra/renewal.key")
                )
                require(staging.extend(db, t, p, r, v, execution, command, signer))
            else:
                staging.renew(db, t, p, r, v, command)
            db.flush()
        finally:
            pilot.close()
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return True


def assemble(root, role, factory, pilot):
    from orchestrail_v2.infra.gitlab import ProjectGitLab

    scope = Scope(root, role)
    info = {"pilot": pilot, "stage_gitlab": True, "scope": scope}
    if scope.configs is not None:
        require(
            isinstance(pilot, ProjectGitLab)
            and pilot.root == root / "private/infra/projects"
            and pilot.configs == scope.configs and pilot.adapters.keys() == scope.configs.keys()
        )
        from m2_registry import Memberships, assigned, reconcile

        require(not pilot.demo)
        with factory() as db:
            if db.get_bind().dialect.name == "postgresql":
                from m1_audit import onboarding_functions, version

                require(version(db.connection()) == "0009")
                if role == "m2-api":
                    onboarding_functions(db.connection())
                    info["onboarding_roles"] = Memberships(scope)
            for project, adapter in pilot.adapters.items():
                config = scope.configs[project]
                require(
                    not adapter.write_enabled
                    and adapter.org == scope.org
                    and {r["node_selector"] for r in config["repos"]} == {scope.node}
                    and adapter.users == config["users"]
                    and adapter._pairs == config["credentials"]
                )
                security = [
                    uid
                    for uid, assigned_role in assigned(db, project)
                    if assigned_role == "INDEPENDENT_SECURITY"
                ]
                require(reconcile(db, root, project, "check", security))
    else:
        require(
            pilot is None
            and not any(
                k.startswith(("ORCHESTRAIL_GITLAB_", "ORCHESTRAIL_OIDC_"))
                for k in os.environ
            )
        )
    factory.configure(info=info)
    return scope


def serve(root, role):
    from service import ORIGIN, protect
    from orchestrail_v2.api import engine

    args = dict(
        proxy_headers=False, access_log=False, log_config=None, limit_concurrency=48
    )
    require(engine.NODE == os.environ["ORCHESTRAIL_NODE"])
    if role == "m2-api":
        from orchestrail_v2.api.app import app

        require(app.state.execution and not app.state.sandbox)
        assemble(root, role, app.state.session_factory, app.state.pilot)
        app.state.m2 = True
        args.update(proxy_headers=True, forwarded_allow_ips="*")
        return uvicorn.run(protect(app, ORIGIN), uds=str(root / "run/api.sock"), **args)
    factory = sessionmaker(
        engine_for(os.environ["ORCHESTRAIL_DATABASE_URL"], pool_pre_ping=True),
        expire_on_commit=False,
    )
    from orchestrail_v2.infra.gitlab import configured

    if role == "relay":
        from orchestrail_v2.infra.vault import reconcile_on_startup

        with factory() as db:
            reconcile_on_startup(db)
    pilot = configured(False) if role == "relay" else None
    scope = assemble(root, role, factory, pilot)
    if role == "control":
        url = urlsplit(auth.endpoint(os.environ["ORCHESTRAIL_NODE_CONTROL"]))
        return uvicorn.run(
            control_app(factory, scope.node), host=url.hostname, port=url.port, **args
        )
    from orchestrail_v2.node import service, temporal

    if role == "node":
        from m2_engineer import Business
        from orchestrail_v2.ai.drivers import engineer
        from orchestrail_v2.infra.storage import isolate_worker

        isolate_worker()
        # Pin the approved mode at node startup. Changes require a new worker.
        cli = Business(root, factory=factory)
        engineer.bind_native(cli.provider, cli.permitted, job_aware=True)
    else:
        require(role == "relay")
    run = service.serve if role == "node" else temporal.relay
    return asyncio.run(run(factory, os.environ["ORCHESTRAIL_TEMPORAL"]))
