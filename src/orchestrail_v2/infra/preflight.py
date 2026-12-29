"""Only allowlisted outcomes leave a probe. No database initialization."""

import argparse
import asyncio
import json
import os
from ..ai.probe import probe as probe_ai
from ..ai.port import mode as ai_mode
from datetime import UTC, datetime
from threading import Thread, BoundedSemaphore
from typing import Literal
import httpx
from pydantic import BaseModel

from . import identity, storage, runtime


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
    from sqlalchemy import create_engine

    url = os.environ["ORCHESTRAIL_DATABASE_URL"]
    if not url.startswith("postgresql+psycopg://"):
        return False
    engine = create_engine(
        url, connect_args={"connect_timeout": 3, "options": "-c statement_timeout=2500"}
    )
    try:
        with engine.connect() as db:
            return db.exec_driver_sql("SHOW server_version_num").scalar().startswith("16")
    finally:
        engine.dispose()


def gitlab():
    from .gitlab import LiveGitLab

    git = LiveGitLab()
    with git.http:
        for key in git.projects:
            if not git.secret(key)[1] or not git.observer(key):
                raise KeyError("missing injection")
        try:
            return all(git.verify(k, user) is True for k in git.projects for user in git.users)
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
    from temporalio.client import Client
    from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest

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


def check(name, sandbox=False):
    mode, keys, probe = PROBES[name]
    if name == "ai_executor":
        mode = ai_mode().upper()
    result = ["UNREACHABLE"]

    def run():
        try:
            result[0] = "READY" if probe() else "DEGRADED"
        except KeyError:
            result[0] = "NOT_CONFIGURED"
        except (ValueError, TypeError, httpx.HTTPStatusError):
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    data = report()
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        for name, row in data.items():
            print(name, row["status"], row["mode"], row["checked_at"], row["summary"])
    return int(any(row["status"] != "READY" for row in data.values()))


def dashboard(sandbox, *, execution=True):
    components = report(True, sandbox)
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
    statuses = {
        v["status"] for k, v in components.items() if k != "ai_executor" or v["status"] != "READY"
    }
    overall = next(iter(statuses)) if len(statuses) == 1 else "DEGRADED"
    return dict(
        components=components,
        overall_status=overall,
        mode="SANDBOX" if sandbox else "PILOT",
        checked_at=datetime.now(UTC),
        summary=SUMMARY[overall],
    )


if __name__ == "__main__":
    raise SystemExit(main())
