import json
import os
from collections import Counter
from typing import Annotated
from urllib.parse import urlsplit
from uuid import uuid4

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.routing import Match

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from orchestrail_v2.persistence.models import (
    ArtifactRow,
    Base,
    DecisionRow,
    DeliveryRepoRow,
    ProjectRoleRow,
    ProjectRow,
    TaskRevisionRow,
    TaskRow,
    TaskRunRow,
    TaskTimelineEventRow,
    UserAccessRow,
    utcnow,
)
from orchestrail_v2.persistence.seed import seed_v2_1_demo_data

from ..ai import ledger, port
from ..infra.database import database_url as parse_database_url
from ..infra.database import engine_for
from ..workspace import registry as projects
from ..runner.profile import summary as command_summary
from ..node import registry
from ..node import routes as node_routes
from . import governance, plans, project_onboarding, views
from . import schemas as s
from . import tasks as task_routes
from .auth import (
    COOKIE,
    assert_task_read_access,
    get_current_actor,
    install_auth,
    roles,
)
from .contract import configure_schema
from .control import halts
from .errors import fail, install_errors, responses
from .events import InvalidationBroker


class WriteBoundary:
    """Bound ASGI frames before JSON parsing, including chunked requests."""

    def __init__(self, app, *, sandbox, origin):
        self.app = app
        self.sandbox = sandbox
        self.origin = origin

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD"}:
            return await self.app(scope, receive, send)

        async def deny(status, code):
            error = dict(code=code, message="请求未通过安全校验", retryable=False,
                         operation_id=uuid4().hex, details={})
            await JSONResponse({"error": error}, status_code=status)(scope, receive, send)

        app = scope["app"]
        headers = Headers(scope=scope)
        registered = any(r.matches(scope)[0] == Match.FULL for r in app.routes)
        # These three operations depend on node.auth.identity. That dependency
        # rejects browser credentials, Origin and Sec-* and authenticates the body.
        machine = app.state.execution and any(
            r.endpoint in {node_routes.register, node_routes.heartbeat, node_routes.beat}
            and r.matches(scope)[0] == Match.FULL for r in node_routes.router.routes
        )
        if registered and not self.sandbox and not machine and (
            "x-actor-id" in headers or not self.origin
            or headers.getlist("origin") != [self.origin]
            or headers.getlist("sec-fetch-site") not in (["same-origin"], ["none"])
        ):
            return await deny(403, "ROLE_FORBIDDEN")
        if not registered or (self.sandbox and not scope["path"].startswith("/v2/admin/projects")):
            return await self.app(scope, receive, send)
        data = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            chunk = event.get("body", b"")
            if len(data) + len(chunk) > 128 * 1024:
                return await deny(413, "ADMISSION_BLOCKED")
            data.extend(chunk)
            if not event.get("more_body"):
                break

        async def bounded():
            nonlocal data
            if data is None:
                return await receive()
            body, data = bytes(data), None
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, bounded, send)


def public_origin():
    callback = urlsplit(os.getenv("ORCHESTRAIL_OIDC_CALLBACK_URL", ""))
    origin = os.getenv("ORCHESTRAIL_PUBLIC_ORIGIN") or f"{callback.scheme}://{callback.netloc}"
    target = urlsplit(origin)
    if (target.scheme == "https" and target.hostname and "@" not in target.netloc
            and origin == "https://" + target.netloc):
        return origin


def visible_tasks(actor):
    return (
        select(TaskRow)
        .where(TaskRow.owner_user_id == actor["id"], TaskRow.org_id == actor["org_id"])
        .join(UserAccessRow, UserAccessRow.task_id == TaskRow.id)
        .where(
            UserAccessRow.user_id == actor["id"],
            UserAccessRow.can_read_material,
            ~UserAccessRow.revoked,
        )
    )


def revision(row):
    return s.Revision(
        **vars(row),
        **{
            k: v
            for k, v in (row.source_refs_json or {}).items()
            if k in s.Revision.model_fields and k not in vars(row) and k != "acceptance_criteria"
        },
        acceptance_criteria=json.loads(row.acceptance_criteria_json),
    )


def create_app(database_url=None, *, env=None, allow_sandbox_auth=None, oidc=None):
    environment = env or os.getenv("ORCHESTRAIL_ENV", "production")
    enabled = (
        allow_sandbox_auth
        if allow_sandbox_auth is not None
        else os.getenv("ORCHESTRAIL_ALLOW_SANDBOX_AUTH") == "true"
    )
    sandbox = environment in ("dev", "test") and enabled is True
    url = (
        database_url
        or os.getenv("ORCHESTRAIL_DATABASE_URL")
        or ("sqlite:///./orchestrail_wave1.db" if sandbox else "sqlite://")
    )
    if (
        not sandbox
        and oidc is None
        and os.getenv("ORCHESTRAIL_OIDC_ISSUER")
        and not url.startswith("postgresql+psycopg://")
    ):
        raise ValueError("OIDC deployment requires ORCHESTRAIL_DATABASE_URL=postgresql+psycopg://…")
    options = {}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            options["poolclass"] = StaticPool
    if sandbox and os.getenv("ORCHESTRAIL_LOCAL_PILOT") == "true":
        import tempfile
        from pathlib import Path

        parsed = parse_database_url(url)
        path = (
            parsed.query.get("host", "")
            if parsed.get_backend_name() == "postgresql"
            else parsed.database
        )
        if (
            parsed.host
            or not path
            or parsed.get_backend_name() not in ("sqlite", "postgresql")
            or not any(
                p.resolve() in Path(path).resolve().parents
                for p in (Path("/tmp"), Path(tempfile.gettempdir()))
            )
        ):
            raise ValueError("pilot requires a temporary local database or socket")
    engine = engine_for(url, pool_pre_ping=True, **options)
    factory = sessionmaker(engine, expire_on_commit=False)
    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            for verb in ("DELETE", "UPDATE"):
                conn.exec_driver_sql(
                    f"CREATE TRIGGER IF NOT EXISTS audit_{verb} BEFORE {verb} ON control_audit BEGIN SELECT RAISE(ABORT, 'immutable record'); END"
                )
    if sandbox:
        with factory() as db:
            seed_v2_1_demo_data(db)

    broker = InvalidationBroker(engine)
    app = FastAPI(
        title="Orchestrail V2-3",
        version="2.3",
        lifespan=broker.lifespan,
        description="生产使用 OIDC + HttpOnly Secure SameSite=Lax Cookie。仅 dev/test 且 ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true 可使用本地登录、X-Actor-Id 与沙箱撤权。写请求使用 Idempotency-Key。遇 409 请重读，428 需软预算审批。",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        responses=responses(500),
    )
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.broker = broker
    app.state.sandbox = sandbox
    from ..infra.gitlab import configured
    from ..infra.gitlab import enabled as delivery_enabled
    from .local_gitlab import LocalGitLab
    app.state.pilot = (
        LocalGitLab()
        if sandbox
        and os.getenv("ORCHESTRAIL_EXECUTION") == "true"
        and os.getenv("ORCHESTRAIL_LOCAL_PILOT") == "true"
        else configured(sandbox)
    )
    from ..infra.gitlab import ProjectGitLab, routing_snapshot
    from ..infra import vault
    from starlette.concurrency import run_in_threadpool

    root = vault.configured_root()
    app.state.vault = vault.Vault(root) if root else None
    if root:
        try:
            with factory() as db:
                vault.reconcile_on_startup(db, root)
                with app.state.vault.locked(db) as loaded:
                    prior = app.state.pilot
                    demo = prior.demo if isinstance(prior, ProjectGitLab) else prior
                    fresh = ProjectGitLab(loaded, demo=demo, root=root)
                    if isinstance(prior, ProjectGitLab):
                        prior.demo = None
                        prior.close()
                    app.state.pilot = fresh
        except Exception:
            # Keep unrelated routes available. The managed write path fails closed.
            if isinstance(app.state.pilot, ProjectGitLab):
                app.state.pilot.close()
            app.state.pilot = None

    @app.middleware("http")
    async def routes(request, call_next):
        pilot = app.state.pilot
        if isinstance(pilot, ProjectGitLab):
            try:
                await run_in_threadpool(pilot.refresh, factory.kw["info"].get("scope"))
            except Exception:
                return JSONResponse({"error": dict(
                    code="CREDENTIAL_VAULT_UNAVAILABLE", message="私有托管暂不可用",
                    retryable=True, operation_id=uuid4().hex, details=dict(reason="REFRESH"),
                )}, 503)
        with routing_snapshot(pilot):
            return await call_next(request)

    factory.configure(info={"pilot": app.state.pilot, "sandbox": sandbox,
                            "stage_gitlab": registry.mode() == "TEMPORAL"})
    app.state.execution = os.getenv("ORCHESTRAIL_EXECUTION") == "true"
    app.add_middleware(WriteBoundary, sandbox=sandbox, origin=public_origin())
    install_errors(app)

    def get_db():
        with factory() as db:
            yield db

    install_auth(app, get_db, oidc)
    Actor = Annotated[dict, Depends(get_current_actor)]
    DB = Annotated[Session, Depends(get_db)]
    read = responses(401, 403, 404, 422)

    @app.get("/v2/health")
    def health(db: DB) -> s.Health:
        return dict(
            default_project_id=None,
            workspace_scope_summary="登录后仅显示本人所属项目，默认模拟交付。",
            status="ok", ai_executor_mode=port.mode(), **registry.health(db, app.state.execution),
            **app.state.auth_policy,
            milestone="V2-3",
            mode="CONTROL_PLANE",
            real_delivery_enabled=bool(app.state.pilot) and not getattr(app.state, "m2", False)
            and (not isinstance(app.state.pilot, ProjectGitLab) or app.state.pilot.live
                 or any(a.write_enabled for a in app.state.pilot.adapters.values())),
            git_delivery_integration="builtin-git-cli+internal-gitlab-rest",
            external_mcp_required=False,
        )

    @app.get("/v2/inbox", responses=read)
    def inbox(actor: Actor, db: DB, project_id: str | None = None) -> s.Inbox:
        stmt = (
            visible_tasks(actor)
            .add_columns(DecisionRow, TaskRevisionRow)
            .join(DecisionRow, DecisionRow.task_id == TaskRow.id)
            .join(TaskRevisionRow, TaskRevisionRow.id == DecisionRow.revision_id)
            .where(
                DecisionRow.org_id == actor["org_id"],
                DecisionRow.status == "OPEN",
                (DecisionRow.expires_at.is_(None)) | (DecisionRow.expires_at > utcnow()),
                DecisionRow.owner_user_id == actor["id"],
                TaskRevisionRow.task_id == TaskRow.id,
                TaskRow.project_id.in_(
                    select(ProjectRoleRow.project_id).filter_by(user_id=actor["id"], role="DEVELOPER")
                ),
                DecisionRow.revision_id == TaskRow.current_revision_id,
                DecisionRow.run_id == TaskRow.active_run_id,
            )
        )
        if project_id is not None:
            stmt = stmt.where(TaskRow.project_id == project_id)
        items = [
            dict(
                **vars(d),
                decision_id=d.id,
                task_title=t.title,
                project_id=t.project_id,
                revision_no=r.revision_no,
                state_version=t.state_version,
                readonly_phase_note="以任务详情 available_actions 为准",
            )
            for t, d, r in db.execute(stmt.order_by(DecisionRow.id))
        ]
        return dict(actor=actor, items=items)

    @app.get("/v2/tasks", responses=read)
    def tasks(
        actor: Actor,
        db: DB,
        project_id: str | None = None,
        stage: str | None = None,
        q: str | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ) -> s.Tasks:
        allowed = TaskRow.id.in_(visible_tasks(actor).with_only_columns(TaskRow.id))
        stmt = (
            select(
                TaskRow,
                TaskRevisionRow,
                allowed,
                select(func.count())
                .select_from(TaskRunRow)
                .where(TaskRunRow.task_id == TaskRow.id)
                .correlate(TaskRow)
                .scalar_subquery(),
            )
            .join(
                TaskRevisionRow,
                (TaskRevisionRow.id == TaskRow.current_revision_id)
                & (TaskRevisionRow.task_id == TaskRow.id),
            )
            .where(TaskRow.owner_user_id == actor["id"], TaskRow.org_id == actor["org_id"])
        )
        if project_id is not None:
            stmt = stmt.where(TaskRow.project_id == project_id)
        if stage:
            stmt = stmt.where(allowed, TaskRow.stage_label == stage)
        if q:
            stmt = stmt.where(
                allowed,
                TaskRow.title.icontains(q, autoescape=True) | TaskRow.id.icontains(q, autoescape=True),
            )
        total = db.scalar(select(func.count()).select_from(stmt.subquery()))
        result = []
        for t, r, ok, runs_count in db.execute(
            stmt.order_by(TaskRow.id).offset((page - 1) * page_size).limit(page_size)
        ):
            item = dict(vars(t))
            if not ok:
                item.update(
                    title="[权限已撤销 · 受限内容已隐藏]",
                    external_source="[已隐藏]",
                    stage_label="权限撤销 · 受阻",
                )
            result.append(
                dict(
                    **item,
                    revision_no=r.revision_no,
                    runs_count=runs_count,
                    fix_rounds_used=r.fix_rounds_used,
                    fix_rounds_limit=r.fix_rounds_limit,
                    access_revoked=not ok,
                    blocked_reason=None if ok else "PERMISSION_REVOKED",
                )
            )
        return dict(
            actor=actor,
            tasks=result,
            pagination=dict(page=page, page_size=page_size, total=total),
        )

    @app.get("/v2/tasks/{task_id}", responses=read, response_model_exclude_unset=True)
    def detail(task_id: str, actor: Actor, db: DB, revision_id: str | None = None) -> s.Detail:
        task, owner = assert_task_read_access(db, actor, task_id)
        versions = {
            r.id: revision(r)
            for r in db.scalars(
                select(TaskRevisionRow)
                .where(TaskRevisionRow.task_id == task_id)
                .order_by(TaskRevisionRow.revision_no.desc())
            )
        }
        selected = revision_id or task.current_revision_id
        if selected not in versions or task.current_revision_id not in versions:
            fail(404)
        history = selected != task.current_revision_id
        editable = owner and not history and "DEVELOPER" in roles(db, actor, task.project_id)

        def scoped(model):
            return select(model).where(model.task_id == task_id, model.revision_id == selected)

        decisions = (
            db.scalars(
                scoped(DecisionRow)
                .where(
                    DecisionRow.run_id == task.active_run_id,
                    DecisionRow.owner_user_id == actor["id"],
                    DecisionRow.org_id == actor["org_id"],
                    DecisionRow.status == "OPEN",
                    (DecisionRow.expires_at.is_(None)) | (DecisionRow.expires_at > utcnow()),
                )
                .order_by(DecisionRow.id)
            ).all()
            if editable
            else []
        )
        # Project only authorized columns. Quarantined objects never enter the ORM identity map.
        clean = (ArtifactRow.sanitization_status == "CLEAN") & (
            ArtifactRow.user_access_until > utcnow()
        )
        evidence = (
            select(
                ArtifactRow.id,
                ArtifactRow.run_id,
                ArtifactRow.kind,
                ArtifactRow.sanitization_status,
                case((clean, ArtifactRow.title), else_="材料不可用").label("title"),
                clean.label("visible_in_normal_view"),
                case((clean, ArtifactRow.tested_commits_hash)).label("tested_commits_hash"),
                case((clean, ArtifactRow.summary)).label("summary"),
                case(
                    (
                        ~clean,
                        func.coalesce(ArtifactRow.evidence_missing_reason, "材料隔离或已过期"),
                    )
                ).label("evidence_missing_reason"),
            )
            .where(
                ArtifactRow.org_id == actor["org_id"],
                ArtifactRow.task_id == task_id,
                ArtifactRow.revision_id == selected,
                ArtifactRow.kind != "COMMAND_LOG",
            )
            .order_by(ArtifactRow.id)
        )
        artifacts = [
            {k: v for k, v in row.items() if v is not None} for row in db.execute(evidence).mappings()
        ]
        projection = {}
        if app.state.execution:
            from .projections import detail as execution_detail

            projection = execution_detail(db, task, selected, editable, decisions)
        extra = pilot_views.task_fields(db, task, selected, editable) if app.state.pilot else {}
        repositories = list(
            pilot_views.ledger_rows(
                db, actor, app.state.pilot,
                db.scalars(scoped(DeliveryRepoRow).order_by(DeliveryRepoRow.id)),
            )
        )
        if sandbox and app.state.pilot:
            repositories.extend(pilot_views.sandbox_plan(db, task, selected, decisions))
        return dict(
            **projection,
            task=dict(**vars(task), **extra, can_decide=editable, readonly_workspace_only=not editable),
            revision=versions[selected],
            current_revision=versions[task.current_revision_id],
            viewing_revision=versions[selected],
            revisions=list(versions.values()),
            is_viewing_history=history,
            runs=ledger.runs(db,task,scoped(TaskRunRow).order_by(TaskRunRow.run_no.desc())),
            open_decisions=decisions,
            artifacts=artifacts,
            delivery_repositories=repositories,
            **views.detail_fields(db, task, actor, selected, editable, decisions),
        )

    @app.get("/v2/tasks/{task_id}/timeline", responses=read)
    def timeline(
        task_id: str,
        actor: Actor,
        db: DB,
        after_sequence: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=200),
    ) -> s.Timeline:
        assert_task_read_access(db, actor, task_id)
        rows = db.scalars(
            select(TaskTimelineEventRow)
            .where(
                TaskTimelineEventRow.task_id == task_id,
                TaskTimelineEventRow.task_sequence > after_sequence,
            )
            .order_by(TaskTimelineEventRow.task_sequence)
            .limit(limit + 1)
        ).all()
        return dict(
            task_id=task_id,
            last_sequence=rows[:limit][-1].task_sequence if rows else after_sequence,
            has_more=len(rows) > limit,
            events=rows[:limit],
        )

    @app.get(
        "/v2/tasks/{task_id}/events",
        response_class=StreamingResponse,
        responses={
            **read,
            200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
        },
    )
    def events(
        task_id: str,
        request: Request,
        actor: Actor,
        follow: bool = True,
        last_event_id: int = Header(0, alias="Last-Event-ID", ge=0, le=2147483647),
    ):
        """follow=true 订阅就绪后首帧为无 ID 注释 : connected，随后按序补发并保持心跳；follow=false 只补发。Last-Event-ID 为最后的数字 task_sequence。timeline_event {task_id,run_id,task_sequence,tag,title} 仅固定安全标题；todo_updated {task_id,decision_id,state_version,todo_version,action:REFRESH_REQUIRED}；permission_invalidated {type,task_id,reason_code,occurred_at} 后关流。断线时全量核对待办。"""
        with factory() as db:
            assert_task_read_access(db, actor, task_id)
        stream = broker.stream(
            factory,
            task_id,
            actor["id"],
            request.cookies.get(COOKIE),
            request.headers.get("X-Actor-Id") if sandbox else None,
            last_event_id,
            follow,
            sandbox,
        )
        return StreamingResponse(
            stream, media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    @app.get("/v2/deliveries", responses=read)
    def deliveries(
        actor: Actor, db: DB, status: str | None = None, project_id: str | None = None
    ) -> s.Deliveries:
        stmt = visible_tasks(actor)
        if project_id is not None:
            stmt = stmt.where(TaskRow.project_id == project_id)
        query = select(DeliveryRepoRow).where(
            DeliveryRepoRow.task_id.in_(stmt.with_only_columns(TaskRow.id))
        )
        if status:
            query = query.where(DeliveryRepoRow.repo_status == status)
        rows = db.scalars(query.order_by(DeliveryRepoRow.id)).all()
        counts = Counter(r.repo_status for r in rows if r.mode == "REAL")
        return dict(
            actor=actor,
            repositories=list(pilot_views.ledger_rows(db, actor, app.state.pilot, rows)),
            summary=dict(
                pending_confirm=counts["PENDING"] + counts["PENDING_CONFIRM"],
                unknown_reconcile=counts["UNKNOWN_RECONCILE"]
                + counts["WRITE_UNKNOWN"]
                + counts["IN_FLIGHT"],
                partial=counts["PARTIAL"] + counts["PUSHED"],
                verified_mr=counts["MR_VERIFIED"] + counts["REUSED_MR"],
                simulated=sum(r.mode == "SIMULATION" for r in rows),
            ),
        )

    @app.get("/v2/projects", responses={
        **read, 200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
    })
    def project_list(actor: Actor, db: DB) -> s.Projects:
        visible = select(ProjectRoleRow.project_id).where(ProjectRoleRow.user_id == actor["id"])
        rows = db.scalars(select(ProjectRow).where(
            ProjectRow.org_id == actor["org_id"], ProjectRow.id.in_(visible),
            ProjectRow.readiness_status == "READY"
        ).order_by(ProjectRow.id))
        items = [
            dict(project_id=p.id, name=p.name, policy_version=p.policy_version,
                 readiness_status=p.readiness_status, repo_count=len(projects.registry(p)),
                 real_delivery_allowed=delivery_enabled(p), **projects.settings(p))
            for p in rows
        ]
        return dict(actor=actor, items=items, default_project_id=items[0]["project_id"] if items else None)

    @app.get("/v2/projects/{project_id}/readiness", responses=read)
    def readiness(project_id: str, actor: Actor, db: DB) -> s.Readiness:
        p = db.get(ProjectRow, project_id)
        if not p or p.org_id != actor["org_id"]:
            fail(404)
        if not roles(db, actor, project_id):
            fail(403, "ROLE_FORBIDDEN")
        return dict(
            **vars(p),
            project_id=p.id, **registry.readiness(db, p, sandbox),
            real_delivery_allowed=delivery_enabled(p),
            blocking_reasons=[] if p.readiness_status == "READY" else [p.readiness_status],
            repositories=[r.wire() for r in projects.registry(p).values()],
            command_profile_summary=command_summary(p),
            **projects.settings(p),
            checks=governance.checks(p),
            emergency_halts=halts(db, p),
        )

    from . import evidence, execution, pilot_views, simulation

    modules = [task_routes, plans, governance, project_onboarding]
    if os.getenv("ORCHESTRAIL_EXECUTION") == "true":
        from . import acceptance, delivery_real, execution_reads, impacts

        modules.extend([execution, execution_reads, impacts, evidence, simulation, delivery_real, acceptance, node_routes])
    if sandbox and app.state.execution:
        modules.append(pilot_views)
    for module in modules:
        app.include_router(module.router)

    if sandbox:
        from .sandbox_access import install_access

        install_access(app, broker, Actor, DB)
    configure_schema(app, sandbox)
    return app


app = create_app()
