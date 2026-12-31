"""Offline only. Substitute the Temporal server and pin the temporary executable."""

import asyncio
from contextlib import suppress
import logging
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import warnings


def start():
    root = Path.cwd()
    role, control, preview, store, origin, sha = sys.argv[1:]
    assert root.is_relative_to(Path("/private/tmp")) and origin.startswith(
        "http://127.0.0.1:"
    )
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy/mn01/access"))
    # Move only checkout lease time. CLI grants, sessions, evidence, node heartbeats
    # and the delivery decision must remain on their real clocks.
    from orchestrail_v2.workspace import staging

    def lease_time():
        flag = root / "run/simulated-handoff-expiry"
        return time.time() + (3601 * int(flag.read_text() or "1") if flag.exists() else 0)

    staging.time = SimpleNamespace(time=lease_time)
    import service
    import injection
    import engineer197
    import uvicorn

    service.ROOT = engineer197.APP = root
    service.PRIVATE = root / "private"
    engineer197.CLI = root / "fixture-cli"
    if (root / "account").exists():
        import hashlib
        import model_http197

        engineer197.ACCOUNT = root / "account"
        engineer197.CLI = engineer197.ACCOUNT / ".engineer/bin/engineer"
        model_http197.AUTHORITY = hashlib.sha256(b"192.0.2.1:80").hexdigest()
    engineer197.CLI_SHA = sha
    injection.PREVIEW = preview
    injection.M2_RUNTIME["ORCHESTRAIL_NODE_CONTROL"] = control
    injection.STORAGE["ORCHESTRAIL_MINIO"] = store
    if role in ("m2-api", "relay") or (root / "account").exists():
        import m1_project

        m1_project.ORIGIN = origin

    def api(app, **kwargs):
        assert kwargs["uds"] == str(root / "run/api.sock")
        assert app.state.m2 and not app.state.sandbox
        assert app.state.pilot.adapters and not app.state.pilot.live
        assert app.state.auth_policy["auth_mode"] == "oidc"
        app.state.pilot.close()

    if role == "m2-api":
        uvicorn.run = api

    from temporalio.client import Client
    from temporalio import worker

    class ClientFixture:
        def __init__(self, namespace):
            self.namespace = namespace

        async def start_workflow(self, workflow, run, **kwargs):
            assert role == "relay"
            assert kwargs["task_queue"] == os.environ["ORCHESTRAIL_TEMPORAL_TASK_QUEUE"]
            assert kwargs["id"] == "run-" + run and kwargs["start_signal"] == "command"
            assert len(kwargs["start_signal_args"]) == 1
            return SimpleNamespace(result_run_id="synthetic-execution")

    async def connect(target, *, namespace, **kwargs):
        assert target == injection.M2_RUNTIME["ORCHESTRAIL_TEMPORAL"]
        assert namespace == injection.NAMESPACE
        return ClientFixture(namespace)

    class Worker:
        def __init__(self, client, *, task_queue, activities, workflows, **kwargs):
            from orchestrail_v2.node import registry
            from orchestrail_v2.api.engine import NODE

            assert role == "node" and not any(
                k.startswith(
                    (
                        "ORCHESTRAIL_GITLAB_",
                        "ORCHESTRAIL_OIDC_",
                        "CLEAN_",
                        "QUARANTINE_",
                    )
                )
                for k in os.environ
            )
            assert task_queue == registry.queue(NODE) != "orchestrail-196"
            assert client.namespace == injection.NAMESPACE
            assert workflows[0].__name__ == "TaskRunWorkflow"
            self.factory = activities[0].__self__.factory
            assert self.factory.kw["info"]["pilot"] is None

        async def __aenter__(self):
            self.task = asyncio.create_task(self.checked())

        async def checked(self):
            try:
                await self.commands()
            except Exception as exc:
                trace = exc.__traceback__
                while trace:
                    print(trace.tb_lineno, file=sys.stderr)
                    trace = trace.tb_next
                print("failed", flush=True)

        async def __aexit__(self, *exc):
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task

        async def commands(self):
            from orchestrail_v2.node import temporal
            from orchestrail_v2.runner import preview as managed
            from orchestrail_v2.infra.storage import check

            while run := (await asyncio.to_thread(sys.stdin.readline)).strip():
                if run == "check":
                    assert await asyncio.to_thread(check)
                elif run == "reap":
                    with self.factory() as db:
                        managed.reap(db)
                        assert not managed.SERVICES
                else:
                    item = await asyncio.to_thread(
                        temporal.checkpoint, self.factory, run
                    )
                    if not item or item.get("done"):
                        print("idle", flush=True)
                        continue
                    await asyncio.to_thread(temporal.apply, self.factory, item)
                print("ok", flush=True)

    Client.connect = connect
    worker.Worker = Worker
    service.main(role)


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    logging.captureWarnings(True)
    warnings.simplefilter("ignore")
    try:
        start()
    except Exception as exc:
        # Return only source line numbers to the test, never paths or exception messages.
        trace = exc.__traceback__
        while trace:
            print(trace.tb_lineno, file=sys.stderr)
            trace = trace.tb_next
        raise SystemExit(1) from None
