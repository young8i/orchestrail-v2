"""Database-backed sessions. OIDC subjects must be provisioned by issuer and subject."""

import hashlib
import os
import secrets
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Header, Request, Response, Security
from fastapi.security import APIKeyCookie
from pydantic import BaseModel, Field
from sqlalchemy import select, update, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orchestrail_v2.persistence.models import (
    OperationRow,
    ProjectRoleRow,
    ProjectRow,
    SessionRow,
    TaskRow,
    UserAccessRow,
    UserRow,
    utcnow,
)

from ..diagnostics import private_requests
from .errors import fail, responses
from .schemas import Me, User

COOKIE = "orchestrail_session"
cookie_auth = APIKeyCookie(name=COOKIE, auto_error=False)
Key = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^\S+$")
]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(db, token, dev_user=None, *, sandbox=False):
    if dev_user is None:
        if not token:
            fail(401)
        dev_user = db.scalar(
            select(SessionRow.user_id).where(
                SessionRow.token_hash == digest(token),
                SessionRow.sandbox == sandbox,
                SessionRow.revoked_at.is_(None),
                SessionRow.expires_at > utcnow(),
            )
        )
    user = db.get(UserRow, dev_user) if dev_user else None
    if not user:
        fail(401)
    return User.model_validate(user, from_attributes=True).model_dump()


def get_current_actor(request: Request, token: str | None = Security(cookie_auth)):
    dev_user = request.headers.get("X-Actor-Id") if request.app.state.sandbox else None
    with request.app.state.session_factory() as db:
        return authenticate(db, token, dev_user, sandbox=request.app.state.sandbox)


def roles(db, user, project=None):
    stmt = (
        select(ProjectRoleRow.role)
        .join(ProjectRow)
        .where(ProjectRoleRow.user_id == user["id"], ProjectRow.org_id == user["org_id"])
    )
    if project:
        stmt = stmt.where(ProjectRoleRow.project_id == project)
    return sorted(set(db.scalars(stmt)))


def assert_task_read_access(session: Session, actor: dict, task_id: str):
    task = session.get(TaskRow, task_id)
    if not task or task.org_id != actor["org_id"]:
        fail(404)
    owner = task.owner_user_id == actor["id"]
    access = session.get(UserAccessRow, (actor["id"], task_id))
    if not access or access.revoked or not access.can_read_material:
        if owner or (access and access.revoked):
            fail(403, "PERMISSION_REVOKED", "权限已撤销，请联系项目管理员")
        fail(403, "OWNER_ONLY_FORBIDDEN", "未获得材料读取权")
    return task, owner


def issue(db, user_id, response, secure, old_token=None):
    now = utcnow()
    if old_token:
        db.execute(
            update(SessionRow)
            .where(SessionRow.token_hash == digest(old_token))
            .values(revoked_at=now)
        )
    token = secrets.token_urlsafe(32)
    db.add(
        SessionRow(
            token_hash=digest(token),
            sandbox=not secure,
            user_id=user_id,
            expires_at=now + timedelta(hours=8),
        )
    )
    for path in ("/v2", "/preview") if os.getenv("ORCHESTRAIL_EXECUTION") == "true" else ("/v2",):
        response.set_cookie(
            COOKIE, token, max_age=28800, httponly=True, secure=secure, samesite="lax", path=path
        )


def lock_operation(db, org, key):
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(2,hashtext(:key))"), {"key": org + ":" + key})


def once(db, user, key, action, target, payload, result, effect):
    """Reserve the key and commit the receipt and mutation atomically."""
    lock_operation(db, user.org_id, key)
    op = OperationRow(
        org_id=user.org_id,
        operation_id=key,
        actor_user_id=user.id,
        action=action,
        target_id=target,
        payload_hash=digest(payload),
        http_status=200,
        response_json=result,
    )
    db.add(op)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        old = db.get(OperationRow, (user.org_id, key))
        if not old:
            raise
        if (old.actor_user_id, old.action, old.target_id, old.payload_hash) != (
            user.id,
            action,
            target,
            digest(payload),
        ):
            fail(409, "IDEMPOTENCY_PAYLOAD_MISMATCH")
        return old.response_json
    effect()
    db.commit()
    return result


class Logout(BaseModel):
    logged_out: bool


class Login(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)


def install_auth(app, get_db, oidc=None):
    from ..infra import identity, preflight

    enterprise = oidc is None and not app.state.sandbox

    @app.get(
        "/v2/admin/infra-readiness",
        response_model=preflight.InfraReadiness,
        response_model_exclude_unset=True,
        responses=responses(401, 403),
    )
    def readiness(actor=Depends(get_current_actor), db=Depends(get_db)):
        if not {"AUDITOR", "PLATFORM_ADMIN", "OPS", "PROJECT_MANAGER"}.intersection(
            roles(db, actor)
        ):
            fail(403, "ROLE_FORBIDDEN")
        return preflight.dashboard(app.state.sandbox, execution=app.state.execution, db=db, org=actor["org_id"])

    @app.get("/v2/me", response_model=Me, responses=responses(401))
    def me(actor=Depends(get_current_actor), db=Depends(get_db)):
        from ..infra.gitlab import for_project, mapped

        assigned = roles(db, actor)
        pilots = []
        if app.state.pilot and "DEVELOPER" in assigned:
            projects = db.scalars(
                select(ProjectRow).join(ProjectRoleRow).where(
                    ProjectRow.org_id == actor["org_id"],
                    ProjectRoleRow.user_id == actor["id"],
                    ProjectRoleRow.role == "DEVELOPER",
                ).order_by(ProjectRow.id)
            )
            for project in projects:
                try:
                    git = for_project(project, app.state.pilot)
                    if git and (
                        (app.state.sandbox and project.id == "mall-core")
                        or (not app.state.sandbox and mapped(db, project, actor["id"], git))
                    ):
                        pilots.append(project.id)
                except Exception:
                    # A stale private binding cannot grant visibility or affect another tenant.
                    continue
        return dict(
            user=actor,
            roles=assigned,
            milestone="V2-3",
            server_time=utcnow(),
            capabilities=dict(
                real_delivery_pilot_projects=pilots,
                can_manage_project_onboarding="PLATFORM_ADMIN" in assigned,
                can_create_task="DEVELOPER" in assigned,
                can_manage_project_policy="PROJECT_POLICY_ADMIN" in assigned,
                can_trigger_emergency_halt=bool(
                    {"PROJECT_MANAGER", "PLATFORM_ADMIN"}.intersection(assigned)
                ),
                can_verify_ops_safe_stop="OPS" in assigned,
                can_review_quarantine="INDEPENDENT_SECURITY" in assigned,
                can_view_audit_logs=bool({"AUDITOR", "PLATFORM_ADMIN"}.intersection(assigned)),
            ),
        )

    def logout_identity(token=Security(cookie_auth), db=Depends(get_db)):
        return authenticate(db, token, sandbox=app.state.sandbox)

    @app.post("/v2/auth/logout", responses=responses(401, 409, 422))
    def logout(
        key: Key,
        response: Response,
        actor=Depends(logout_identity),
        token=Security(cookie_auth),
        db=Depends(get_db),
    ) -> Logout:
        result = once(
            db,
            db.get(UserRow, actor["id"]),
            key,
            "logout",
            digest(token),
            "",
            {"logged_out": True},
            lambda: setattr(db.get(SessionRow, digest(token)), "revoked_at", utcnow()),
        )
        for path in ("/v2", "/preview"):
            response.delete_cookie(
                COOKIE, path=path, secure=not app.state.sandbox, httponly=True, samesite="lax"
            )
        return result

    if app.state.sandbox:

        @app.post("/v2/auth/login", responses=responses(401, 409, 422))
        def login(
            body: Login, key: Key, request: Request, response: Response, db=Depends(get_db)
        ) -> Login:
            """仅 dev/test 显式开启沙箱后注册。每次切换身份使用新键。"""
            user = db.get(UserRow, body.user_id)
            if not user:
                fail(401)
            return once(
                db,
                user,
                key,
                "login",
                user.id,
                body.model_dump_json(),
                body.model_dump(),
                lambda: issue(db, user.id, response, False, request.cookies.get(COOKIE)),
            )

    if not app.state.sandbox and oidc is None and os.getenv("ORCHESTRAIL_OIDC_ISSUER"):
        from authlib.integrations.starlette_client import OAuth

        issuer = os.environ["ORCHESTRAIL_OIDC_ISSUER"]
        if (
            not issuer.startswith("https://")
            or not os.environ["ORCHESTRAIL_OIDC_CALLBACK_URL"].startswith("https://")
            or len(os.environ["ORCHESTRAIL_OIDC_STATE_SECRET"]) < 32
        ):
            raise ValueError(
                "OIDC requires HTTPS and a random state secret of at least 32 characters"
            )
        oidc = OAuth().register(
            "internal",
            server_metadata_url=identity.settings(),
            client_id=os.environ["ORCHESTRAIL_OIDC_CLIENT_ID"],
            client_secret=os.environ["ORCHESTRAIL_OIDC_CLIENT_SECRET"],
            client_kwargs={"scope": "openid", "code_challenge_method": "S256", **identity.transport()},
        )
    app.state.auth_policy = dict(
        auth_mode="sandbox" if app.state.sandbox else "oidc" if oidc is not None else "oidc_only",
        allow_sandbox_auth=app.state.sandbox,
        oidc_login_url="/v2/auth/oidc/start"
        if oidc is not None and not app.state.sandbox
        else None,
    )
    if oidc is None:
        return
    from starlette.middleware.sessions import SessionMiddleware
    from starlette.responses import RedirectResponse

    app.add_middleware(
        SessionMiddleware,
        secret_key=os.environ["ORCHESTRAIL_OIDC_STATE_SECRET"],
        https_only=True,
        max_age=600,
        session_cookie="oidc_state",
        path="/v2/auth/oidc",
    )

    def redirect(path):
        return RedirectResponse(
            path,
            status_code=302,
            headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
        )

    @app.get(
        "/v2/auth/oidc/start", response_model=None, status_code=302, responses=responses(401, 422)
    )
    async def start(request: Request, next: str = "/"):
        try:
            if len(request.query_params.getlist("next")) > 1:
                raise ValueError()
            target = identity.destination(next)
        except ValueError:
            fail(422)
        request.session.clear()
        state = secrets.token_urlsafe(32)
        try:
            with private_requests():
                if enterprise:
                    identity.validate(await oidc.load_server_metadata())
                result = await oidc.authorize_redirect(
                    request, os.environ["ORCHESTRAIL_OIDC_CALLBACK_URL"], state=state
                )
        except Exception:
            request.session.clear()
            return redirect("/?oidc_error=OIDC_CALLBACK_FAILED")
        request.session["return"] = [digest(state), target]
        return result

    @app.get(
        "/v2/auth/oidc/callback",
        response_model=Login,
        responses={
            **responses(401),
            302: {"description": "同源 SPA 回跳，失败时只带固定 oidc_error"},
        },
    )
    async def callback(request: Request, response: Response, db=Depends(get_db)):
        binding = request.session.pop("return", None)
        if not binding and (enterprise or request.query_params):
            fail(401)
        if binding:
            states = request.query_params.getlist("state")
            if len(states) != 1 or not secrets.compare_digest(binding[0], digest(states[0])):
                request.session.clear()
                return redirect("/?oidc_error=OIDC_STATE_MISMATCH")
            target = identity.destination(binding[1])

        def denied():
            request.session.clear()
            if binding:
                return redirect("/?oidc_error=OIDC_CALLBACK_FAILED")
            fail(401)

        try:
            if binding and (
                "error" in request.query_params or len(request.query_params.getlist("code")) != 1
            ):
                return denied()
            with private_requests():
                if enterprise:
                    identity.validate(await oidc.load_server_metadata())
                token = await oidc.authorize_access_token(request)
        except Exception:
            return denied()
        request.session.clear()
        claims = token.get("userinfo") or {}
        if (
            not token.get("id_token")
            or not claims.get("sub")
            or claims.get("iss") != os.environ["ORCHESTRAIL_OIDC_ISSUER"]
        ):
            return denied()
        user = db.scalar(
            select(UserRow).where(
                UserRow.oidc_issuer == claims["iss"], UserRow.oidc_subject == claims["sub"]
            )
        )
        if not user:
            return denied()
        if getattr(app.state,"oidc_user190",None) is not None and (
            user.id!=app.state.oidc_user190 or claims["sub"]!=os.environ["OT190_SUBJECT"]
            or claims.get("roles")!=["DEVELOPER" if user.id=="wang" else "INDEPENDENT_SECURITY"]
            or roles(db,dict(id=user.id,org_id=user.org_id),"mall-core")!=claims["roles"]
        ):
            return denied()
        if getattr(app.state, "m2", False):
            assigned = roles(db, dict(id=user.id, org_id=user.org_id))
            if len(assigned) != 1 or claims.get("roles") != assigned or claims.get("org_id") != user.org_id:
                return denied()
        if enterprise and not identity.permits(
            claims, user.org_id, roles(db, dict(id=user.id, org_id=user.org_id))
        ):
            return denied()
        if binding:
            response = redirect(target)
        issue(db, user.id, response, True, request.cookies.get(COOKIE))
        db.commit()
        return response if binding else Login(user_id=user.id)
