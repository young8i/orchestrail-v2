"""Only temporary private PG16 clusters, never an existing database URL."""

import json
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from threading import Barrier

import httpx
import pytest
from orchestrail_v2.persistence.concurrency import StaleStateVersion, advance_state
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


@contextmanager
def server(env):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        fd = sock.fileno()
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "orchestrail_v2.api.app:app", "--fd", str(fd)],
            env=env,
            pass_fds=(fd,),
        )
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}/v2/", timeout=5, trust_env=False
            ) as client:
                for _ in range(150):
                    assert process.poll() is None
                    try:
                        if client.get("health").is_success:
                            break
                    except httpx.ConnectError:
                        time.sleep(0.05)
                else:
                    pytest.fail("server startup timeout")
                yield client
        finally:
            process.terminate()
            process.wait(timeout=10)


@pytest.fixture(scope="module")
def workers(cluster):
    engine, env = cluster
    with ExitStack() as stack:
        yield engine, stack.enter_context(server(env)), stack.enter_context(server(env))


def test_constraints_and_concurrent_cas(workers):
    engine, _, _ = workers
    with engine.begin() as conn:
        version = conn.scalar(text("SELECT state_version FROM tasks WHERE id='TASK-1025'"))
        conn.execute(text("UPDATE task_runs SET status='FAILED' WHERE task_id='TASK-1025'"))

    def race(call):
        gate = Barrier(2)

        def run(i):
            with Session(engine) as db:
                db.connection()
                gate.wait(timeout=5)
                try:
                    call(db, i)
                    db.commit()
                    return "ok"
                except IntegrityError as exc:
                    return exc.orig.diag.constraint_name
                except StaleStateVersion as exc:
                    assert exc.details["current_state_version"] == version + 1
                    return str(exc)

        with ThreadPoolExecutor(2) as pool:
            return sorted(pool.map(run, [1, 2]))

    assert race(lambda db, i: advance_state(db, "TASK-1025", version)) == ["STALE_STATE_VERSION", "ok"]
    assert race(
        lambda db, i: db.execute(
            text(
                "INSERT INTO task_runs(id,task_id,revision_id,run_no,node_id,status,attempt_fence_token,summary,created_at) VALUES (:id,'TASK-1025','REV-1025-1',:n,'n','RUNNING',1,'',now())"
            ),
            {"id": f"r{i}", "n": i + 1},
        )
    ) == ["ok", "uq_active_run_per_task"]
    with pytest.raises(IntegrityError, match="ck_fix_rounds_bound"), engine.begin() as conn:
        conn.execute(text("UPDATE task_revisions SET fix_rounds_used=4"))


def test_cross_process_replay_and_revoke(workers):
    engine, a, b = workers
    assert a.post(
        "auth/login", headers={"Idempotency-Key": "login"}, json={"user_id": "wang"}
    ).is_success
    b.cookies.update(a.cookies)
    url = "tasks/TASK-1024/events"
    history = b.get(url + "?follow=false", headers={"Last-Event-ID": "2"})
    assert history.text.count("event: timeline_event") == 2
    assert [line for line in history.text.splitlines() if line.startswith("id:")] == ["id: 3", "id: 4"]
    assert ": connected" not in history.text
    assert b.get(url + "?follow=false", headers={"Last-Event-ID": "4"}).content == b""
    with b.stream("GET", url + "?follow=true", headers={"Last-Event-ID": "2"}) as replay_stream:
        frames = replay_stream.iter_lines()
        assert [next(frames), next(frames)] == [": connected", ""]
        assert [next(frames) for _ in range(8)][::4] == ["id: 3", "id: 4"]
        assert next(frames) == ": heartbeat"

    started = time.perf_counter()
    with a.stream("GET", url + "?follow=true", headers={"Last-Event-ID": "4"}) as stream:
        headers_ms = (time.perf_counter() - started) * 1000
        assert stream.status_code == 200
        assert stream.headers["content-type"].startswith("text/event-stream")
        assert stream.headers["cache-control"] == "no-store"
        assert stream.headers["x-accel-buffering"] == "no"
        assert stream.headers["x-content-type-options"] == "nosniff"
        lines = stream.iter_lines()
        assert next(lines) == ": connected"
        first_ms = (time.perf_counter() - started) * 1000
        print(f"Last-Event-ID=4 headers={headers_ms:.2f}ms first_body_line={first_ms:.2f}ms")
        assert next(lines) == ""
        assert headers_ms <= first_ms < 1500
        with engine.connect() as conn:
            conn.execute(text("UPDATE user_access SET revoked=true WHERE user_id='wang'"))
            conn.rollback()
            conn.execute(
                text("UPDATE decisions SET todo_version=todo_version+1 WHERE task_id='TASK-1024'")
            )
            conn.commit()

        def event(name):
            identifier = None
            for line in lines:
                if line.startswith("id:"):
                    identifier = line
                if line.startswith("event:"):
                    assert line == "event: " + name
                    data_line = next(lines)
                    assert identifier is not None
                    print(identifier, line, data_line, sep="\n")
                    return json.loads(data_line.removeprefix("data: "))
            pytest.fail("stream ended early")

        todo = event("todo_updated")
        assert set(todo) == {"task_id", "decision_id", "state_version", "todo_version", "action"}
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO task_timeline_events VALUES ('e5','TASK-1024','RUN-1024-2',5,'SECRET','SECRET','SECRET','2026-12-25T00:00:00Z')"
                )
            )
        data = event("timeline_event")
        assert data["task_sequence"] == 5 and "SECRET" not in str(data)
        replay = b.get(url + "?follow=false", headers={"Last-Event-ID": "4"})
        assert (
            replay.text.count("event:") == 1 and "id: 5" in replay.text and "SECRET" not in replay.text
        )
        start = time.monotonic()
        r = b.post(
            "_sandbox/access",
            headers={"X-Actor-Id": "ops", "Idempotency-Key": "block"},
            json={
                "user_id": "wang",
                "task_id": "TASK-1024",
                "revoked": True,
                "can_read_material": False,
                "revoke_reason": "SECRET",
            },
        )
        assert r.status_code == 200
        payload = event("permission_invalidated")
        elapsed = time.monotonic() - start
        print(f"revocation={1000*elapsed:.2f}ms")
        assert elapsed < 1.5
        assert set(payload) == {"type", "task_id", "reason_code", "occurred_at"}
        assert payload["reason_code"] == "PERMISSION_REVOKED"
        assert list(lines) == [""]
    for client in (a, b):
        for path in (url + "?follow=false", "tasks/TASK-1024", "tasks/TASK-1024/timeline"):
            assert client.get(path).status_code == 403


def test_cross_process_logout(workers):
    engine, a, b = workers
    assert a.post(
        "auth/login", headers={"Idempotency-Key": "li-login"}, json={"user_id": "li"}
    ).is_success
    b.cookies.clear()
    b.cookies.update(a.cookies)
    started = time.perf_counter()
    with a.stream("GET", "tasks/TASK-1025/events?follow=true", headers={"Last-Event-ID": "1"}) as stream:
        headers_ms = (time.perf_counter() - started) * 1000
        chunks = stream.iter_raw()
        first = next(chunks)
        first_ms = (time.perf_counter() - started) * 1000
        print(f"Last-Event-ID=1 headers={headers_ms:.2f}ms first_chunk={first_ms:.2f}ms")
        assert first == b": connected\n\n"
        assert headers_ms <= first_ms < 1500
        assert b.post("auth/logout", headers={"Idempotency-Key": "li-end"}).is_success
        assert b"event: permission_invalidated" in b"".join(chunks)
    assert a.get("me").status_code == 401


def test_wave1_parallel_dispatch_and_notifications(workers):
    from sqlalchemy.orm import sessionmaker
    from orchestrail_v2.api.outbox import dispatch
    from test_wave1 import create, send, SUBMIT, detail, binding

    engine, a, b = workers
    factory = sessionmaker(engine, expire_on_commit=False)
    path = create(a)
    owner = {"X-Actor-Id": "wang"}
    with a.stream("GET", path + "/events", headers={**owner, "Last-Event-ID": "1"}) as stream:
        lines = stream.iter_lines()
        assert [next(lines), next(lines)] == [": connected", ""]

        def frame(name):
            for line in lines:
                if line.startswith("event:"):
                    assert line == "event: " + name
                    data = next(lines)
                    assert "测试任务" not in data and "验证" not in data
                    return json.loads(data.removeprefix("data: "))
            pytest.fail("premature EOF")

        started = send(b, path + "/revisions", SUBMIT, status=202)
        assert frame("timeline_event")["task_sequence"] == 2
        with engine.connect() as conn:
            cmd = conn.scalar(
                text("SELECT id FROM outbox_commands WHERE run_id=:run"), {"run": started["run_id"]}
            )
        with ThreadPoolExecutor(2) as pool:
            a1, a2 = pool.map(lambda _: dispatch(factory, cmd), [1, 2])
        assert a1 == a2 and a1["business_code_writes"] == a1["real_remote_writes"] == 0
        assert frame("timeline_event")["task_sequence"] == 3
        todo = frame("todo_updated")
        assert todo["todo_version"] == 1 and todo["state_version"] == 3
        view = detail(b, path)
        assert len(view["open_decisions"]) == len(view["plan_versions"]) == 1
        plan = view["plan_versions"][0]
        send(
            b,
            path + "/plans/" + plan["plan_version_id"] + "/testcases",
            dict(expected_state_version=3, expected_todo_version=1, testcases=plan["testcases"]),
            method="PUT",
        )
        assert frame("timeline_event")["task_sequence"] == 4
        assert frame("todo_updated")["todo_version"] == 2
        url, body = binding(detail(b, path))
        with engine.begin() as db:
            db.execute(
                text(
                    "ALTER TABLE outbox_commands ADD CONSTRAINT fail_develop CHECK (command_type <> 'DEVELOP')"
                )
            )
        try:
            failed = b.post(url, headers={**owner, "Idempotency-Key": "rollback"}, json=body)
            assert failed.status_code == 500
            with engine.connect() as db:
                assert (
                    db.scalar(
                        text("SELECT status FROM decisions WHERE id=:d"), {"d": todo["decision_id"]}
                    )
                    == "OPEN"
                )
                for table in ("idempotency_operations", "control_audit"):
                    assert (
                        db.scalar(text(f"SELECT count(*) FROM {table} WHERE operation_id='rollback'"))
                        == 0
                    )
        finally:
            with engine.begin() as db:
                db.execute(text("ALTER TABLE outbox_commands DROP CONSTRAINT fail_develop"))
        assert detail(b, path)["task"]["state_version"] == 4
        send(b, url, body, status=202, key="rollback")
        assert frame("timeline_event")["task_sequence"] == 5
        assert frame("todo_updated")["state_version"] == 5
        send(
            b,
            "_sandbox/access",
            dict(user_id="wang", task_id=started["task_id"], revoked=True, can_read_material=False),
            "ops",
        )
        assert frame("permission_invalidated")["reason_code"] == "PERMISSION_REVOKED"
        assert list(lines) == [""]


@pytest.mark.parametrize("race", ["same", "different", "switch", "confirm", "switch_twice"])
def test_wave1_concurrent_receipts_and_switch(workers, race):
    from sqlalchemy.orm import sessionmaker
    from orchestrail_v2.api.outbox import dispatch
    from test_wave1 import waiting, SUBMIT, binding

    engine, a, b = workers
    factory = sessionmaker(engine, expire_on_commit=False)
    path, view = waiting(a, factory)
    url, body = binding(view)
    gate = Barrier(2)

    def compete(i):
        target, payload = url, body
        if race == "switch_twice" or (race == "switch" and i):
            target, payload = (
                path + "/revisions",
                dict(SUBMIT, mode="SWITCH_NEW_REVISION", expected_state_version=3),
            )
        if race == "different" and i:
            payload = dict(body, reason="another")
        key = race if race in ("same", "different") else race + str(i)
        gate.wait(timeout=5)
        return (a, b)[i].post(
            target, json=payload, headers={"Idempotency-Key": key, "X-Actor-Id": "wang"}
        )

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(compete, [0, 1]), key=lambda r: r.status_code)
    assert results[0].status_code == 202
    if race == "same":
        assert results[1].status_code == 202 and results[0].json() == results[1].json()
    else:
        assert results[1].status_code == 409
        assert results[1].json()["error"]["code"] == (
            "IDEMPOTENCY_PAYLOAD_MISMATCH" if race == "different" else "STALE_STATE_VERSION"
        )
    task = view["task"]["id"]
    with engine.connect() as db:
        cmds = db.scalars(
            text("SELECT id FROM outbox_commands WHERE task_id=:t AND command_type='DEVELOP'"),
            {"t": task},
        ).all()
        assert len(cmds) == int("resolution_id" in results[0].json())
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM task_runs WHERE task_id=:t AND status IN ('PLANNING','WAITING_PLAN','RUNNING')"
                ),
                {"t": task},
            )
            == 1
        )
        assert not db.scalar(
            text("SELECT count(*) FROM decisions WHERE task_id=:t AND status='OPEN'"), {"t": task}
        )
        assert not db.scalar(text("SELECT count(*) FROM delivery_attempts"))
        assert all(
            r["real_remote_writes"] == r["business_code_writes"] == 0
            for r in db.scalars(text("SELECT record FROM control_audit"))
        )
    if race == "same":

        class LostAck:
            def __init__(self):
                self.accepted = {}
                self.calls = 0

            def accept(self, command_key, kind, payload):
                self.calls += 1
                receipt = self.accepted.setdefault(
                    command_key, dict(command_key=command_key, workflow_exec_id="local-test")
                )
                if self.calls == 1:
                    raise TimeoutError
                return receipt

        receiver = LostAck()
        with pytest.raises(TimeoutError):
            dispatch(factory, cmds[0], receiver)
        from test_wave1 import send, detail

        assert dispatch(factory, cmds[0]) is None
        assert "SWITCH_NEW_REVISION" not in detail(a, path)["available_actions"]
        blocked = send(
            a,
            path + "/revisions",
            dict(SUBMIT, mode="SWITCH_NEW_REVISION", expected_state_version=4),
            status=409,
        )
        assert blocked["error"]["code"] == "ACTIVE_RUN_CONFLICT"
        assert dispatch(factory, cmds[0], receiver) == dispatch(factory, cmds[0], receiver)
        assert len(receiver.accepted) == 1 and receiver.calls == 2
