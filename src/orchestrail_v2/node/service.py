"""Dedicated Temporal activity, preview and signed heartbeat process."""

import asyncio
import os
import re
from datetime import timedelta
from urllib.parse import urlsplit

import uvicorn
from sqlalchemy import select
from temporalio.client import Client
from temporalio.worker import Worker

from ..workspace.platform import family
from ..api import engine
from ..infra import preflight, runtime
from ..persistence import models as m
from . import auth, preview, registry, temporal
from .workflow import TaskRunWorkflow


def containers():
    """Only inventory resources marked for this node, including after restart."""
    result = runtime.docker(
        "ps",
        "--filter",
        "label=orchestrail.node=" + engine.NODE,
        "--format",
        '{{.Names}} {{.Label "orchestrail.run"}}',
    )
    return {
        pair[0][8:]: pair[1]
        for line in result.splitlines()
        if re.fullmatch("preview-[a-f0-9]{32} [a-f0-9]{32}", line)
        for pair in [line.split()]
    }


def health():
    from ..browser.port import probe_available

    return preflight.check("docker").status == "READY", probe_available()


class Monitor:
    def __init__(self, factory, slots, endpoint):
        self.factory = factory
        self.control = auth.endpoint(os.environ["ORCHESTRAIL_NODE_CONTROL"])
        self.slots = slots
        self.endpoint = endpoint
        self.orphans = {}

    def post(self, method, **body):
        result = auth.call(
            engine.NODE,
            self.control,
            "/v2/internal/nodes/" + method,
            dict(node_id=engine.NODE, **body),
        )
        if result["node_id"] != engine.NODE:
            raise ValueError("unexpected node")
        return result

    def status(self):
        if self.factory.kw.get("info", {}).get("scope"):
            from ..browser.playwright_runner import available

            return False, [registry.PLAY] if available() else []
        return health()

    def register(self):
        ready, runners = self.status()
        scoped = self.factory.kw.get("info", {}).get("scope")
        caps = ["snapshot"] if scoped else ["snapshot", "docker"]
        with self.factory() as db:
            current = db.get(m.Node, engine.NODE)
            org = current and current.org_id or auth.trust(engine.NODE)["org_id"]
            projects = list(registry.supported(db, engine.NODE, org))
        if os.getenv("ORCHESTRAIL_AI_EXECUTOR") == "cli_agent":
            caps.append("cli_agent:engineer")
        self.post(
            "register",
            os_family=family(), supported_projects=projects,
            deployment_mode=os.getenv("ORCHESTRAIL_NODE_DEPLOYMENT", "LOCAL_ISOLATED"),
            temporal_task_queue=registry.queue(engine.NODE),
            max_concurrency=self.slots,
            capabilities=caps + ["browser:" + r for r in (runners if scoped else (registry.PLAY, registry.EGO))],
            docker_ready=ready,
            browser_runners=runners,
            preview_proxy_endpoint=self.endpoint,
        )

    def beat(self):
        ready, runners = self.status()
        inventory = containers() if ready else {}
        with self.factory() as db:
            row = db.get(m.Node, engine.NODE)
            total = registry.active(db, row)
            projects = list(registry.supported(db, engine.NODE, row.org_id))
            from ..runner.preview import reap
            from ..workspace.maintenance import collect

            reap(db)
            collect(db, engine.NODE)
            known = set(
                db.scalars(
                    select(m.TestServiceLeaseRow.id).where(
                        m.TestServiceLeaseRow.id.in_(inventory),
                        m.TestServiceLeaseRow.node_id == row.id,
                    )
                )
            )
        result = self.post(
            "heartbeat",
            os_family=family(), supported_projects=projects,
            active_runs=total,
            active_lease_ids=list(inventory),
            docker_ready=ready,
            browser_runners=runners,
        )
        # A failed transaction may have created a container before lease commit.
        # Never reap a new service during the readiness check or an active TEST.
        now = m.utcnow()
        self.orphans = {
            key: self.orphans.get(key, now) for key in inventory.keys() - known
        }
        expired = set(result["expired_lease_ids"]) & known
        expired.update(
            k
            for k, start in self.orphans.items()
            if now - start > timedelta(minutes=10)
        )
        for lease in expired:
            runtime.DockerRuntimeAdapter(
                inventory[lease], lease, os.environ["ORCHESTRAIL_DOCKER_IMAGE"]
            ).stop()

    async def run(self):
        register = True
        while True:
            try:
                if register:
                    await asyncio.to_thread(self.register)
                await asyncio.to_thread(self.beat)
                register = False
            except Exception:
                # Missing registration and lost responses are both safe to replay.
                register = True
            await asyncio.sleep(registry.INTERVAL)


async def serve(factory, target):
    from ..api.drill190 import isolated

    if isolated(factory) or registry.mode() != "TEMPORAL":
        raise ValueError("invalid worker scope")
    config = auth.trust(engine.NODE)
    endpoint = urlsplit(config["endpoint"])
    slots = int(os.environ["ORCHESTRAIL_NODE_SLOTS"])
    if not 1 <= slots <= 256:
        raise ValueError("invalid slots")
    monitor = Monitor(factory, slots, config["endpoint"])
    tls = {}
    if endpoint.scheme == "https":
        tls = dict(
            ssl_certfile=os.environ["ORCHESTRAIL_NODE_CERT_FILE"],
            ssl_keyfile=os.environ["ORCHESTRAIL_NODE_KEY_FILE"],
        )
    client = await Client.connect(
        target, namespace=os.getenv("ORCHESTRAIL_TEMPORAL_NAMESPACE", "default")
    )
    impl = temporal.Activities(factory)
    worker = Worker(
        client,
        task_queue=registry.queue(engine.NODE),
        workflows=[TaskRunWorkflow],
        activities=[impl.read, impl.advance],
        max_concurrent_activities=slots,
    )
    server = uvicorn.Server(
        uvicorn.Config(
            preview.application(factory),
            host=endpoint.hostname,
            port=endpoint.port,
            access_log=False,
            proxy_headers=False,
            log_config=None,
            **tls,
        )
    )
    async with worker:
        server_task = asyncio.create_task(server.serve())
        while not server.started:
            if server_task.done():
                return await server_task
            await asyncio.sleep(0.05)
        heartbeat = asyncio.create_task(monitor.run())
        try:
            await server_task
        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
