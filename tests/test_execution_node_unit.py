import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from temporalio import workflow
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner

from orchestrail_v2.node import auth, registry, temporal


@pytest.mark.parametrize(
    "base",
    [
        "https://127.0.0.1:8080/path",
        "http://10.1.2.3:8000",
        "https://169.254.169.254:8080",
        "https://operator@127.0.0.1:8080",
        "http://127.0.0.1:9876?x",
        "https://8.8.8.8:8080",
        "https://public.invalid:9876",
        "file:///tmp/untrusted",
        "http://127.0.0.1:80",
    ],
)
def test_endpoint_pin(base):
    with pytest.raises((TypeError, ValueError)):
        auth.endpoint(base)


def test_signal_with_start_replay():
    calls = []

    class Fake:
        namespace = "isolated"

        async def start_workflow(self, fn, run_id, **kw):
            assert fn is temporal.TaskRunWorkflow.run
            assert run_id == "r" and kw["id"] == "run-r"
            assert kw["task_queue"] == "orchestrail-node-n"
            assert kw["start_signal"] == "command"
            policy = kw["id_reuse_policy"].name
            wake = kw["start_signal_args"][0].startswith("NODE_REOPEN:")
            assert policy == ("ALLOW_DUPLICATE" if wake else "REJECT_DUPLICATE")
            calls.append(kw["start_signal_args"])
            return SimpleNamespace(result_run_id="handle")

    async def exercise():
        cls = temporal.TaskRunWorkflow
        SandboxedWorkflowRunner().prepare_workflow(
            workflow._Definition.must_from_class(cls)
        )
        wf = cls()
        wf.command("PLAN:1")
        assert wf.dirty
        wf.dirty = False
        wf.command("PLAN:1")
        assert not wf.dirty
        receiver = temporal.TemporalOutboxReceiver(Fake(), asyncio.get_running_loop())
        payload = dict(run_id="r", node_id="n", namespace="isolated")
        for command in ["PLAN:1", "PLAN:1", "DEVELOP:2", "NODE_REOPEN:3"]:
            ack = await asyncio.to_thread(
                receiver.accept, command, command.split(":")[0], payload
            )
            assert ack["command_key"] == command and ack["workflow_exec_id"] == "handle"
        assert calls == [["PLAN:1"], ["PLAN:1"], ["DEVELOP:2"], ["NODE_REOPEN:3"]]

    asyncio.run(exercise())


def test_schema_baseline():
    current = json.loads(Path("contracts/openapi.json").read_text())
    old = json.loads(
        subprocess.check_output(
            [
                "git",
                "show",
                "b579aee21ac79173e043f87c7febc4a3f95b9499:contracts/openapi.json",
            ]
        )
    )
    assert len(old["paths"]) == 56 and len(old["components"]["schemas"]) == 150
    assert sum(map(len, old["x-error-codes"].values())) == 42
    previous = json.loads(subprocess.check_output([
        "git", "show", "42ba44c62d0d0a4532e347df5d19497aaf0dff6e:contracts/openapi.json"
    ]))["x-error-codes"]
    assert sum(map(len, previous.values())) == 49
    for status, codes in previous.items():
        assert set(codes) <= set(current["x-error-codes"][status])
    base = json.loads(subprocess.check_output([
        "git", "show", "173bc27fc10a136abfa2ce148aea92248f30198d:contracts/openapi.json"
    ]))
    assert len(base["paths"]) == 63 and sum(map(len, base["paths"].values())) == 65
    assert len(base["components"]["schemas"]) == 183
    assert sum(map(len, base["x-error-codes"].values())) == 56
    for status, codes in base["x-error-codes"].items():
        assert set(codes) <= set(current["x-error-codes"][status])
    for path, methods in base["paths"].items():
        assert current["paths"][path] == methods
    for name, schema in base["components"]["schemas"].items():
        updated = current["components"]["schemas"][name]
        assert schema.get("required", []) == updated.get("required", [])
        if name not in {"Capabilities", "Details", "Error"}:
            assert schema == updated
        if name == "Error":
            old_codes = set(schema["properties"]["code"]["enum"])
            assert len(old_codes) == 56 and old_codes <= set(updated["properties"]["code"]["enum"])
        for field, spec in schema.get("properties", {}).items():
            if (name, field) != ("Error", "code"):
                assert spec == updated["properties"][field]
    assert len(current["paths"]) == 70 and sum(map(len, current["paths"].values())) == 74
    assert sum(map(len, current["x-error-codes"].values())) == 65
    for name, schema in old["components"]["schemas"].items():
        now = current["components"]["schemas"][name]
        assert set(schema.get("required", [])) == set(now.get("required", [])), name
        for key, field in schema.get("properties", {}).items():
            if (name, key) != ("Error", "code"):
                assert now["properties"][key] == field, (name, key)
    for path, methods in old["paths"].items():
        for verb, op in methods.items():
            new = current["paths"][path][verb]
            for key in ("requestBody", "security", "operationId"):
                assert new.get(key) == op.get(key)
            assert all(p in new.get("parameters", []) for p in op.get("parameters", []))
            for code, response in op.get("responses", {}).items():
                assert new["responses"][code].get("content") == response.get("content")
    for status, codes in old["x-error-codes"].items():
        assert set(codes) <= set(current["x-error-codes"][status])
    stream = "/v2/tasks/{task_id}/events"
    events = current["paths"][stream]["get"]["x-sse-events"]
    assert events.keys() == old["paths"][stream]["get"]["x-sse-events"].keys() | {
        "execution_node_updated"
    }
    for path, methods in current["paths"].items():
        if path.startswith("/v2/internal/nodes/"):
            assert methods["post"]["security"] == [{"NodeSignature": []}]
    assert current["x-execution-node-egolite"]["offline_seconds"] == registry.TTL


@pytest.mark.parametrize("pg", [False, True])
def test_upgrade_preserves_legacy_data(request, tmp_path, pg):
    if pg:
        engine, env = request.getfixturevalue("cluster")
        assert engine.dialect.server_version_info[0] == 16
    else:
        url = "sqlite:///" + str(tmp_path / "migrate.db")
        env = dict(os.environ, ORCHESTRAIL_DATABASE_URL=url)
        engine = create_engine(url)

    def migrate(cmd):
        subprocess.run(
            [sys.executable, "-m", "alembic", *cmd.split()], env=env, check=True
        )

    migrate("downgrade 0005" if pg else "upgrade 0005")
    with engine.begin() as db:
        for stmt in (
            "INSERT INTO projects(id,org_id,name,policy_version,policy_updated_at,readiness_status,repos_json,checks_json) VALUES ('p6','org','legacy','v',CURRENT_TIMESTAMP,'READY','[]','[]')",
            "INSERT INTO tasks(id,org_id,project_id,owner_user_id,owner_name,title,external_source,current_revision_id,active_run_id,state_version,stage_label,closure_state,updated_at) VALUES ('t6','org','p6','u','u','old','','v6','r6',8,'TEST','OPEN',CURRENT_TIMESTAMP)",
            "INSERT INTO task_revisions(id,task_id,revision_no,goal,pinned_policy_release_id,fix_rounds_used,fix_rounds_limit,acceptance_criteria_json) VALUES ('v6','t6',1,'legacy','p',2,3,'[]')",
            "INSERT INTO task_runs(id,task_id,revision_id,run_no,node_id,status,attempt_fence_token,summary,created_at) VALUES ('r6','t6','v6',1,'node6','RUNNING',9,'test',CURRENT_TIMESTAMP)",
            "INSERT INTO execution_nodes(id,capabilities,heartbeat) VALUES ('node6','[]',CURRENT_TIMESTAMP)",
        ):
            db.execute(text(stmt))
    for cmd in ("upgrade 0006", "downgrade 0005", "upgrade 0006"):
        migrate(cmd)
        with engine.begin() as db:
            assert (
                db.scalar(
                    text("SELECT fix_rounds_used FROM task_revisions WHERE id='v6'")
                )
                == 2
            )
            assert (
                db.scalar(
                    text("SELECT attempt_fence_token FROM task_runs WHERE id='r6'")
                )
                == 9
            )
            if cmd.startswith("upgrade"):
                for table, key in (("tasks", "t6"), ("task_revisions", "v6")):
                    assert (
                        db.scalar(
                            text(
                                f"SELECT execution_node_id FROM {table} WHERE id='{key}'"
                            )
                        )
                        == "node6"
                    )
                assert (
                    db.scalar(
                        text("SELECT browser_runner FROM task_runs WHERE id='r6'")
                    )
                    == registry.PLAY
                )
                assert (
                    db.scalar(
                        text(
                            "SELECT max_concurrency FROM execution_nodes WHERE id='node6'"
                        )
                    )
                    == 1
                )
    migrate("upgrade head")
    migrate("check")
    if not pg:
        engine.dispose()


def test_worker_heartbeat_and_orphan_inventory(monkeypatch):
    from datetime import timedelta
    from sqlalchemy.orm import sessionmaker
    from orchestrail_v2.node import service
    from orchestrail_v2.persistence import models as m

    factory = sessionmaker(create_engine("sqlite://"))
    m.Base.metadata.create_all(factory.kw["bind"])
    node, endpoint = service.engine.NODE, "http://127.0.0.1:40001"
    with factory.begin() as session:
        session.add(
            m.Node(id=node, org_id="org", capabilities=[], heartbeat=m.utcnow())
        )

    calls, removed = [], []
    orphan, run = "f" * 32, "c" * 32

    def post(node_id, base, path, payload):
        assert node_id == payload["node_id"] == node
        assert base == "http://127.0.0.1:40002"
        calls.append((path, payload))
        return dict(node_id=node, expired_lease_ids=["d" * 32])

    def docker(*args):
        assert "label=orchestrail.node=" + node in args
        return f"unrelated item\npreview-{orphan} {run}"

    monkeypatch.setenv("ORCHESTRAIL_NODE_CONTROL", "http://127.0.0.1:40002")
    monkeypatch.setenv("ORCHESTRAIL_DOCKER_IMAGE", "sha256:" + "a" * 64)
    monkeypatch.setattr(service, "health", lambda: (True, [registry.PLAY]))
    monkeypatch.setattr(auth, "call", post)
    monkeypatch.setattr(service.runtime, "docker", docker)
    monkeypatch.setattr(
        service.runtime.DockerRuntimeAdapter,
        "stop",
        lambda self: removed.append(self.name),
    )
    monitor = service.Monitor(factory, 2, endpoint)
    monitor.register()
    monitor.beat()
    assert calls[0][0] == "/v2/internal/nodes/register"
    assert calls[0][1]["max_concurrency"] == 2 and calls[0][1][
        "temporal_task_queue"
    ] == registry.queue(node)
    assert calls[1][0] == "/v2/internal/nodes/heartbeat"
    assert calls[1][1]["active_lease_ids"] == [orphan] and not removed
    monitor.orphans[orphan] -= timedelta(minutes=11)
    monitor.beat()
    assert removed == ["preview-" + orphan]
    factory.kw["bind"].dispose()


def test_sdk_history_replay():
    """A deterministic SDK replay, with no Temporal process or network."""
    from datetime import timedelta
    from temporalio.api.history import v1 as hv
    from temporalio.api.enums.v1 import EventType
    from temporalio.api.common.v1 import Payloads, WorkflowType, ActivityType
    from temporalio.api.taskqueue.v1 import TaskQueue
    from temporalio.client import WorkflowHistory
    from temporalio.converter import DataConverter
    from temporalio.worker import Replayer
    from orchestrail_v2.node.workflow import TaskRunWorkflow
    import re

    async def replay_history():
        run = "a" * 32
        uid = "9804be14-1efc-4d34-a93c-be64291a7bd2"
        queue = TaskQueue(name="orchestrail-node-offline")
        events = []

        def record(label, **kw):
            field = re.sub("(?<!^)(?=[A-Z])", "_", label).lower()
            ev = hv.HistoryEvent(
                event_id=len(events) + 1,
                event_type=EventType.Value("EVENT_TYPE_" + field.upper()),
                **{
                    field + "_event_attributes": getattr(hv, label + "EventAttributes")(
                        **kw
                    )
                },
            )
            ev.event_time.FromSeconds(1730000000 + len(events))
            events.append(ev)
            return ev.event_id

        async def encode(item):
            return Payloads(payloads=await DataConverter.default.encode([item]))

        def tick():
            s = record(
                "WorkflowTaskScheduled",
                task_queue=queue,
                start_to_close_timeout=timedelta(seconds=10),
                attempt=1,
            )
            st = record("WorkflowTaskStarted", scheduled_event_id=s)
            return record(
                "WorkflowTaskCompleted", scheduled_event_id=s, started_event_id=st
            )

        async def activity(name, idx, item, output):
            s = record(
                "ActivityTaskScheduled",
                activity_id=str(idx),
                activity_type=ActivityType(name=name),
                task_queue=queue,
                input=await encode(item),
                workflow_task_completed_event_id=tick(),
                start_to_close_timeout=timedelta(seconds=30 if idx != 2 else 360),
            )
            st = record("ActivityTaskStarted", scheduled_event_id=s, attempt=1)
            record(
                "ActivityTaskCompleted",
                scheduled_event_id=s,
                started_event_id=st,
                result=await encode(output),
            )

        record(
            "WorkflowExecutionStarted",
            workflow_type=WorkflowType(name="TaskRunWorkflow"),
            task_queue=queue,
            input=await encode(run),
            workflow_task_timeout=timedelta(seconds=10),
            original_execution_run_id=uid,
            first_execution_run_id=uid,
            attempt=1,
        )
        for i in range(2):
            record(
                "WorkflowExecutionSignaled",
                signal_name="command",
                input=await encode("PLAN:1"),
            )
        item = {"run_id": run, "command": "approved"}
        await activity("node_checkpoint", 1, run, item)
        await activity("node_apply", 2, item, None)
        started = record(
            "TimerStarted",
            timer_id="1",
            start_to_fire_timeout=timedelta(seconds=2),
            workflow_task_completed_event_id=tick(),
        )
        record("TimerFired", timer_id="1", started_event_id=started)
        await activity("node_checkpoint", 3, run, {"done": True})
        record(
            "WorkflowExecutionCompleted",
            workflow_task_completed_event_id=tick(),
            result=await encode(None),
        )
        result = await Replayer(workflows=[TaskRunWorkflow]).replay_workflow(
            WorkflowHistory("run-" + run, events)
        )
        assert result.replay_failure is None
        assert len(events) == 30

    asyncio.run(replay_history())
