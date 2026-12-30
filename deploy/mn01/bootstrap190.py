"""One process, one deployment, one initial submission. No worker or GitLab client."""

import asyncio
import json
import logging
import os
from pathlib import Path
import resource
import re
import sys

from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from orchestrail_v2.api import auth, drill190
from orchestrail_v2.persistence import models as m

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / "bootstrap-private"
HOST = "127.0.0.1:19447"
ORIGIN = "https://" + HOST
CALLBACK = "/v2/auth/oidc/callback"
LOGIN = "/v2/auth/oidc/start"
TARGET = "g3-190-2471-receipt"
HEADS = {
    "order-api": "dbe1862466d2b4469d9825aff9c82afa43dd3684",
    "shop-web": "e77f87f16799b147af642d69b88113ee654e7a19",
}
DRAFT = dict(
    project_id="mall-core",
    title="mn01 G3 190-2471",
    goal="独立演练一次性回执丢失与只读对账",
)
SUBMIT = dict(
    mode="SUBMIT_INITIAL",
    expected_state_version=1,
    delivery_mode="REAL",
    goal=DRAFT["goal"],
    acceptance_criteria=[
        dict(id="A1", title="隔离交付", expected="只使用两仓一次性目标"),
        dict(id="A2", title="回执丢失", expected="重试锁止并只读对账"),
    ],
)
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; connect-src 'self'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'",
}


def eligible(db, user):
    p = db.get(m.ProjectRow, "mall-core")
    if not (
        p
        and user
        and user["id"] == "wang"
        and user["org_id"] == p.org_id
        and auth.roles(db, user, p.id) == ["DEVELOPER"]
        and p.readiness_status == "READY"
    ):
        return False
    repos = json.loads(p.repos_json)
    return (
        len(repos) == 2
        and {r["repo_key"] for r in repos} == HEADS.keys()
        and all(
            r["node"] == r["target_branch"] == TARGET
            and r["status"] == "READY"
            and r["baseline"] == HEADS[r["repo_key"]]
            for r in repos
        )
    )


def portal(api=None):
    app = api or FastAPI()
    from orchestrail_v2.api.steps190 import Steps

    steps = Steps(api.state.session_factory) if api and api.state.execution else None
    lock = asyncio.Lock()
    enabled = (
        api is not None
        and api.state.auth_policy["auth_mode"] == "oidc"
        and not api.state.sandbox
    )

    async def route(req):
        path = req.scope["path"]
        get = req.method == "GET"
        if (
            req.headers.getlist("host") != [HOST]
            or req.url.scheme != "https"
            or req.scope["raw_path"] != path.encode()
            or (req.url.query and path != CALLBACK)
            or any(
                k in req.headers
                for k in ("authorization", "x-actor-id", "transfer-encoding")
            )
            or len(req.headers.getlist("cookie")) > 1
        ):
            return Response(status_code=403)
        if get and path == "/":
            page = (
                '<meta charset="utf-8"><h1>事项 190 · 独立建单</h1><p>ot190_2471_receipt · '
                + TARGET
                + "</p>"
            )
            if enabled:
                page += (
                    '<a href="'
                    + LOGIN
                    + '">本人登录</a><p>'
                    + "mall-core · mn01 G3 190-2471 · REAL · "
                    + DRAFT["goal"]
                    + " · A1 仅双仓一次性目标 · A2 锁止后只读对账"
                    + "</p><pre>"
                    + json.dumps(HEADS, indent=2)
                    + "</pre>"
                    '<button disabled id="action">检查绑定</button><pre id="result"></pre><script src="/start.js"></script>'
                )
            else:
                page += "<p>未启用。须先完成独立身份登记、项目授权与基线复核。禁止使用原入口。</p>"
            return HTMLResponse(page)
        if get and enabled and path in (LOGIN, CALLBACK):
            return None
        if get and enabled and path == "/start.js":
            return Response(
                """(async()=>{
const button=document.querySelector("#action"), out=document.querySelector("#result");
const state=await fetch("/v2/ready");
if(!state.ok){out.textContent="未登录或绑定未通过，请停止";return}
const {task,run}=await state.json();
out.textContent=JSON.stringify({task,run});
if(run){
 const current=await fetch("/v2/step");
 if(!current.ok){out.textContent+=" 暂停，未绑定或无权限";return}
 const step=await current.json();out.textContent=JSON.stringify(step,null,2);
 const refresh=document.createElement("button");refresh.textContent="刷新核对";refresh.onclick=()=>location.reload();document.body.append(refresh);
 if(!step.path){button.textContent="已暂停，请核对状态";return}
 button.textContent=step.label;button.disabled=false;
 button.onclick=async()=>{button.disabled=true;
 const r=await fetch(step.path,{method:"POST",headers:{"Content-Type":"application/json","Idempotency-Key":crypto.randomUUID()},body:JSON.stringify(step.body)});
 const data=await r.json().catch(()=>({}));
 out.textContent=JSON.stringify({status:r.status,code:data.error?.code,delivery:data.delivery_id,blocked:data.blocking_items,result:data.reconcile_outcome},null,2)+" 请刷新核对状态，勿重复提交。";
 };return;
}
button.textContent=task?"本人提交初始修订":"本人新建唯一草稿";button.disabled=false;
button.onclick=async()=>{button.disabled=true;
const res=await fetch(task?"/v2/tasks/"+task+"/revisions":"/v2/tasks",{method:"POST",
headers:{"Content-Type":"application/json","Idempotency-Key":crypto.randomUUID()},
body:JSON.stringify(task?"""
                + json.dumps(SUBMIT)
                + ":"
                + json.dumps(DRAFT)
                + """)});
if(res.status===(task?202:201))location.reload();else out.textContent="停止 "+res.status};
})();""",
                media_type="application/javascript",
            )
        if not enabled:
            return Response(
                status_code=401
                if get and path == "/v2/ready" and not req.cookies
                else 403
            )
        with api.state.session_factory() as db:
            try:
                actor = auth.authenticate(db, req.cookies.get(auth.COOKIE))
            except HTTPException:
                return Response(status_code=401)
            u = db.get(m.UserRow, actor["id"])
            if not (
                u
                and u.oidc_subject
                and u.oidc_issuer == os.environ["ORCHESTRAIL_OIDC_ISSUER"]
                and eligible(db, actor)
            ):
                return Response(status_code=403)
            rows = db.scalars(select(m.TaskRow).limit(2)).all()
            t = rows[0] if rows else None
            if len(rows) > 1 or (
                t
                and (
                    t.id in drill190.FIRST
                    or t.owner_user_id != actor["id"]
                    or t.title != DRAFT["title"]
                    or t.project_id != DRAFT["project_id"]
                    or t.org_id != actor["org_id"]
                )
            ):
                return Response(status_code=403)
            if t:
                from orchestrail_v2.api.control import owner_access

                owner_access(db, actor, t)
                if (
                    db.get(m.ProjectRow, t.project_id).admission.get(
                        "read_allowed", True
                    )
                    is not True
                ):
                    return Response(status_code=403)
            if get and path == "/v2/ready":
                return Response(
                    json.dumps(dict(task=t and t.id, run=t and t.active_run_id)),
                    media_type="application/json",
                )
            if steps and t and t.active_run_id:
                if get and path == "/v2/step":
                    if not drill190.scope(api.state.pilot):
                        drill190.submitted(api.state.session_factory, TARGET)
                    step = steps.current(db, t)
                    return Response(json.dumps(step), media_type="application/json")
                if (
                    req.method == "POST"
                    and req.headers.getlist("origin") == [ORIGIN]
                    and req.headers.get("content-type") == "application/json"
                    and 0 < int(req.headers.get("content-length", "0")) < 16384
                    and len(req.headers.getlist("idempotency-key")) == 1
                ):
                    if not drill190.scope(api.state.pilot):
                        return Response(status_code=403)
                    step = steps.current(db, t)
                    if path == step.get("path") and await req.json() == step["body"]:
                        if path.endswith("/deliveries/execute"):
                            steps.prepare_execution(step)
                        return None
                return Response(status_code=403)
            if (
                req.method == "POST"
                and req.headers.getlist("origin") == [ORIGIN]
                and req.headers.get("content-type") == "application/json"
                and 0 < int(req.headers.get("content-length", "0")) < 4096
                and path == ("/v2/tasks/" + t.id + "/revisions" if t else "/v2/tasks")
                and (not t or (t.state_version == 1 and not t.active_run_id))
                and await req.json() == (SUBMIT if t else DRAFT)
            ):
                return None
            return Response(status_code=403)

    @app.middleware("http")
    async def gate(req: Request, call_next):
        async with lock:
            try:
                res = await route(req)
                if res is None:
                    res = await call_next(req)
                    if (
                        steps
                        and req.url.path.endswith("/delivery-preflight")
                        and res.status_code == 200
                    ):
                        body = b"".join([chunk async for chunk in res.body_iterator])
                        steps.remember(json.loads(body))
                        res = Response(body, media_type="application/json")
            except Exception:
                res = Response(status_code=403)
            res.headers.update(HEADERS)
            return res

    return app


def configured():
    if os.getenv("OT190_ENABLE") != "approved":
        return portal()
    from urllib.parse import urlsplit

    issuer = urlsplit(os.environ["ORCHESTRAIL_OIDC_ISSUER"])
    local = issuer.hostname == "127.0.0.1"
    if local:
        from orchestrail_v2.infra.identity import loopback190

        loopback190("owner", ROOT)
    host = "" if local else (PRIVATE / "issuer-host").read_text()
    url = os.environ["ORCHESTRAIL_DATABASE_URL"]
    if (
        (
            not local
            and (
                not re.fullmatch("[a-z0-9][a-z0-9.-]+[.][a-z]+", host)
                or ".." in host
                or issuer.hostname != host
                or (issuer.port or 443) != 443
            )
        )
        or make_url(url).username != "ot190_api"
        or not drill190.endpoint(make_url(url), TARGET)
        or os.environ["ORCHESTRAIL_ENV"] != "production"
        or os.getenv("ORCHESTRAIL_ALLOW_SANDBOX_AUTH") == "true"
        or (
            os.getenv("ORCHESTRAIL_EXECUTION") == "true"
            and (
                os.getenv("OT190_DECISIONS") != "approved"
                or Path(os.environ["ORCHESTRAIL_LAB"]).resolve()
                != ROOT / "isolated-190" / TARGET
            )
        )
        or os.environ["ORCHESTRAIL_OIDC_CALLBACK_URL"] != ORIGIN + CALLBACK
        or os.environ["ORCHESTRAIL_OIDC_ISSUER"] == "https://127.0.0.1:19445"
        or os.environ["ORCHESTRAIL_NODE"] != TARGET
        or os.environ["ORCHESTRAIL_TEMPORAL_TASK_QUEUE"] != TARGET
    ):
        raise ValueError("invalid deployment")
    from orchestrail_v2.api.app import create_app

    api = create_app(url, env="production", allow_sandbox_auth=False)
    if local:
        if not re.fullmatch("ot190-owner-[a-f0-9]{32}", os.environ["OT190_SUBJECT"]):
            raise ValueError("owner registration required")
        api.state.oidc_user190 = "wang"
    if api.state.execution:
        from orchestrail_v2.ai.port import mode

        if mode() != "deterministic" or not getattr(api.state.pilot, "live", False):
            raise ValueError("isolated execution required")
    with api.state.session_factory() as db:
        if db.execute(
            text(
                "select current_database(),current_user,current_setting('is_superuser')"
            )
        ).one() != (drill190.database(TARGET), "ot190_api", "off"):
            raise ValueError("wrong database")
        u = db.get(m.UserRow, "wang")
        if not (
            u
            and u.oidc_subject
            and u.oidc_issuer == os.environ["ORCHESTRAIL_OIDC_ISSUER"]
            and eligible(db, dict(id=u.id, org_id=u.org_id))
        ):
            raise ValueError("binding required")
    return portal(api)


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    if sys.argv[1:] == ["init"]:
        import provision

        PRIVATE.mkdir(mode=0o700)
        provision.PRIVATE = PRIVATE
        provision.certificates("mn01 isolated bootstrap 190")
    elif sys.argv[1:] == ["serve"]:
        import uvicorn

        uvicorn.run(
            configured(),
            host="127.0.0.1",
            port=19447,
            proxy_headers=False,
            ssl_certfile=str(PRIVATE / "tls.pem"),
            ssl_keyfile=str(PRIVATE / "tls.key"),
            access_log=False,
            log_config=None,
        )
    else:
        raise SystemExit(1)



if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("startup failed") from None
