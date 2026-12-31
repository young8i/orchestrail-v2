"""Only allowlisted outcomes leave a probe. No database initialization."""

import asyncio
import json
import os
from datetime import UTC, datetime
from threading import BoundedSemaphore, Thread
from typing import Literal

import httpx
from pydantic import BaseModel
from fastapi import HTTPException

from ..ai.port import mode as ai_mode
from ..ai.probe import probe as probe_ai
from ..diagnostics import ArgumentParser, private_requests
from . import identity, runtime, storage
from .database import engine_for


class InfraCheck(BaseModel):
    status: Literal["READY", "NOT_CONFIGURED", "DEGRADED", "UNREACHABLE"]
    mode: str
    checked_at: datetime
    summary: str


class InfraComponents(BaseModel):
    execution_node: InfraCheck | None = None
    browser_runner: InfraCheck | None = None
    ai_executor: InfraCheck | None = None
    gitlab: InfraCheck
    docker: InfraCheck
    minio: InfraCheck
    temporal: InfraCheck
    oidc: InfraCheck


class InfraReadiness(BaseModel):
    overall_status: Literal["READY", "NOT_CONFIGURED", "DEGRADED", "UNREACHABLE"]
    mode: Literal["SANDBOX", "PILOT"]
    checked_at: datetime
    summary: str
    components: InfraComponents


def postgres():
    url = os.environ["ORCHESTRAIL_DATABASE_URL"]
    if not url.startswith("postgresql+psycopg://"):
        return False
    engine = engine_for(
        url, connect_args={"connect_timeout": 3, "options": "-c statement_timeout=2500"}
    )
    try:
        with engine.connect() as db:
            return db.exec_driver_sql("SHOW server_version_num").scalar().startswith("16")
    finally:
        engine.dispose()


def gitlab(active=None):
    from .gitlab import LiveGitLab, ProjectGitLab
    from .gitlab_transition import load_projects
    from ..workspace.registry import HTTP

    root = os.getenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR")
    controlled = False
    if root:
        from pathlib import Path
        from .vault import exclusive, generation

        path = Path(root)
        with exclusive(path.parent):
            if (path.parent / "projects.pending").exists():
                raise ValueError("installation pending")
            configs = load_projects(root)
            if active is None and generation(path):
                from sqlalchemy.orm import Session

                engine = engine_for(os.environ["ORCHESTRAIL_DATABASE_URL"])
                try:
                    with Session(engine) as db:
                        active = active_projects(db)
                finally:
                    engine.dispose()
            if active is not None:
                configs = {k: v for k, v in configs.items() if k in active}
            if not configs and not os.getenv("ORCHESTRAIL_GITLAB_BASE_URL"):
                raise KeyError("no active projects")
            bindings = ProjectGitLab(configs, root=root)
        try:
            for project in bindings.adapters:
                with bindings.lease(project) as adapter:
                    controlled |= adapter.policy == HTTP
                    for key in adapter.projects:
                        for user in adapter.users:
                            if adapter.verify(key, user) is not True:
                                return False
        finally:
            bindings.close()
        if not os.getenv("ORCHESTRAIL_GITLAB_BASE_URL"):
            return HTTP if controlled else True
    git = LiveGitLab()
    with git.http:
        for key in git.projects:
            if not git.secret(key)[1] or not git.observer(key):
                raise KeyError("missing injection")
        try:
            ready = all(git.verify(k, user) is True for k in git.projects for user in git.users)
            return HTTP if ready and controlled else ready
        except KeyError:
            return False


def docker():
    image = os.environ["ORCHESTRAIL_DOCKER_IMAGE"]
    runtime.DockerRuntimeAdapter("0" * 32, "0" * 32, image)
    return (
        int(runtime.docker("version", "--format", "{{.Server.Version}}").split(".")[0]) >= 28
        and runtime.docker("image", "inspect", "--format", "{{.Id}}", image) == image
    )


async def temporal():
    from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest
    from temporalio.client import Client

    ns = os.environ["ORCHESTRAIL_TEMPORAL_NAMESPACE"]
    client = await Client.connect(os.environ["ORCHESTRAIL_TEMPORAL"], namespace=ns)
    response = await client.workflow_service.describe_namespace(
        DescribeNamespaceRequest(namespace=ns)
    )
    return response.namespace_info.name == ns


def oidc():
    return identity.validate(
        httpx.get(identity.settings(), **identity.transport(), timeout=3).raise_for_status().json()
    )


PROBES = {
    "ai_executor": ("DETERMINISTIC", "", probe_ai),
    "postgres": ("PG16", "DATABASE_URL", postgres),
    "gitlab": (
        "GITLAB_V4",
        "GITLAB_BASE_URL GITLAB_PROJECTS GITLAB_USERS",
        gitlab,
    ),
    "docker": ("DOCKER", "DOCKER_IMAGE", docker),
    "minio": ("S3", "MINIO REVIEW_SOCKET", storage.check),
    "temporal": (
        "TEMPORAL",
        "TEMPORAL TEMPORAL_NAMESPACE TEMPORAL_TASK_QUEUE",
        lambda: asyncio.run(asyncio.wait_for(temporal(), 5)),
    ),
    "oidc": (
        "OIDC",
        "OIDC_ISSUER OIDC_CLIENT_ID OIDC_CLIENT_SECRET OIDC_STATE_SECRET OIDC_CALLBACK_URL",
        oidc,
    ),
}
SLOTS = BoundedSemaphore(8)
LIMIT = 12
ENGINEER_TRIAL = None
SUMMARY = {
    "READY": "只读核验通过",
    "NOT_CONFIGURED": "缺少必要配置",
    "DEGRADED": "策略或配置未通过",
    "UNREACHABLE": "服务不可达或超时",
}


def active_projects(db, org=None):
    from sqlalchemy import select
    from ..persistence.models import ProjectRow

    stmt = select(ProjectRow.id).where(ProjectRow.readiness_status == "READY")
    if org:
        stmt = stmt.where(ProjectRow.org_id == org)
    return set(db.scalars(stmt))


def check(name, sandbox=False, active=None):
    mode, keys, probe = PROBES[name]
    if name == "ai_executor":
        mode = ai_mode().upper()
    if name == "temporal" and os.getenv("ORCHESTRAIL_DISPATCH_MODE") == "TEMPORAL":
        keys = "TEMPORAL TEMPORAL_NAMESPACE"
    if name == "gitlab" and os.getenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR"):
        keys = "GITLAB_PROJECTS_DIR"
    result = ["UNREACHABLE", False]

    def run():
        try:
            with private_requests():
                outcome = probe(active) if name == "gitlab" and active is not None else probe()
                result[0] = "READY" if outcome else "DEGRADED"
                result[1] = name == "gitlab" and outcome == "CONTROLLED_INTRANET_HTTP"
        except KeyError:
            result[0] = "NOT_CONFIGURED"
        except (ValueError, TypeError, httpx.HTTPStatusError, HTTPException):
            result[0] = "DEGRADED"
        except Exception:
            pass
        finally:
            SLOTS.release()

    if sandbox and name in ("gitlab", "oidc"):
        mode = "SANDBOX"
        result[0] = "NOT_CONFIGURED"
    elif not all(os.getenv("ORCHESTRAIL_" + k) for k in keys.split()) or (
        name == "minio" and not all(os.getenv(k) for k in ("CLEAN_ACCESS_KEY", "CLEAN_SECRET_KEY"))
    ):
        result[0] = "NOT_CONFIGURED"
        mode = {"docker": "LOOPBACK", "minio": "DIRECTORY", "temporal": "LOCAL"}.get(name, mode)
    elif SLOTS.acquire(False):
        thread = Thread(target=run, daemon=True)
        thread.start()
        thread.join(min(LIMIT, 5) if name == "ai_executor" else LIMIT)
    status = result[0]
    summary = SUMMARY[status]
    if result[1]:
        summary += " · 受控内网 HTTP（已锁精确 host:port · 禁跳转/禁代理）"
    if name == "ai_executor" and ENGINEER_TRIAL:
        summary = f"{ENGINEER_TRIAL}。{summary}"
    return InfraCheck(
        status=status, mode=mode, checked_at=datetime.now(UTC), summary=summary
    )


def report(admin=False, sandbox=False):
    return {
        k: check(k, sandbox).model_dump(mode="json") for k in PROBES if not admin or k != "postgres"
    }


def main():
    parser = ArgumentParser(prog="preflight")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    data = report()
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        for name, row in data.items():
            print(name, row["status"], row["mode"], row["checked_at"], row["summary"])
    return int(any(row["status"] != "READY" for row in data.values()))


def dashboard(sandbox, *, execution=True, db=None, org=None):
    from ..node import registry

    rows = registry.items(db, org) if execution and db is not None else []
    active = active_projects(db, org) if db is not None and os.getenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR") else None
    components = {
        k: check(k, sandbox, active).model_dump(mode="json")
        for k in PROBES if k not in ("postgres", "docker")
    }
    now = datetime.now(UTC)
    # The control process has no Docker socket. Only the node can attest the image.
    ready = any(n["status"] == "ONLINE" and n["docker_ready"] for n in rows)
    components["docker"] = InfraCheck(
        mode="DOCKER" if rows else "LOOPBACK", checked_at=now,
        status="READY" if ready else ("DEGRADED" if rows else "NOT_CONFIGURED"),
        summary="节点已核验沙箱镜像" if ready else "无可用节点上报镜像",
    ).model_dump(mode="json")
    # Temporal's namespace and the bundled local probe don't prove that a
    # managed node has registered or advertised a healthy browser runner.
    if execution or not sandbox:
        for key, mode, summary in (
            ("execution_node", "LOCAL_TICK", "独立执行节点未注册，已核实槽位 0"),
            ("browser_runner", "PLAYWRIGHT_DEFAULT", "尚无执行节点上报浏览器驱动健康状态"),
        ):
            components[key] = InfraCheck(
                mode=mode, status="NOT_CONFIGURED", checked_at=datetime.now(UTC), summary=summary
            ).model_dump(mode="json")
    if execution and (rows or registry.mode() == "TEMPORAL"):
        stats = registry.summary(rows)
        runners = registry.available(rows)
        managed = registry.mode() == "TEMPORAL"
        live = ready and managed and components["temporal"]["status"] == "READY"
        components["execution_node"] = InfraCheck(
            checked_at=now, mode="TEMPORAL_NODE" if managed else "LOCAL_TICK",
            status="READY" if live else "DEGRADED",
            summary="在线 {online} 台 · 下线中 {draining} 台 · 离线 {offline} 台 · 槽位 {used_slots}/{total_slots}".format(**stats),
        ).model_dump(mode="json")
        components["browser_runner"] = InfraCheck(
            checked_at=now,
            mode="EGO_LITE_ENABLED" if registry.EGO in runners else "PLAYWRIGHT_DEFAULT"
            if registry.PLAY in runners else "STUB" if any(registry.STUB in n["browser_runners"] for n in rows) else "PLAYWRIGHT_DEFAULT",
            status="READY" if runners else "DEGRADED",
            summary="可用驱动 " + "、".join(runners) if runners else "尚无已核验的真实驱动",
        ).model_dump(mode="json")
    statuses = {
        v["status"] for k, v in components.items() if k != "ai_executor" or v["status"] != "READY"
    }
    overall = next(iter(statuses)) if len(statuses) == 1 else "DEGRADED"
    if rows and components["ai_executor"]["mode"] == "DETERMINISTIC" and overall == "READY":
        overall = "DEGRADED"
    return dict(
        components=components,
        overall_status=overall,
        mode="SANDBOX" if sandbox else "PILOT",
        checked_at=datetime.now(UTC),
        summary=SUMMARY[overall],
    )


if __name__ == "__main__":
    raise SystemExit(main())
