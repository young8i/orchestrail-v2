"""Private temporary PG16 only. No pilot credentials or live access changes."""

import json
from time import perf_counter_ns

from sqlalchemy import text
from test_wave0_postgres import server
import pytest
from test_wave1 import create, send, SUBMIT


@pytest.fixture
def workers(cluster):
    engine, env = cluster
    private = dict(env, ORCHESTRAIL_EXECUTION="true")
    with server(private) as a, server(private) as b:
        yield engine, a, b


def test_new_task_revoke(workers):
    engine, a, b = workers
    path = create(a)
    uid = path.split("/")[-1]
    other = create(b)
    owner = {"X-Actor-Id": "wang"}
    events = path + "/events?follow=true"
    cursor = {**owner, "Last-Event-ID": "1"}
    with engine.connect() as db:
        listeners = db.scalar(
            text(
                "select count(*) from pg_stat_activity where datname=current_database() "
                "and state='idle' and query like 'LISTEN orchestrail_changes%'"
            )
        )
        assert listeners >= 2
    start = perf_counter_ns()
    with a.stream("GET", events, headers=cursor) as response:
        lines = response.iter_lines()
        assert response.status_code == 200 and [next(lines), next(lines)] == [
            ": connected",
            "",
        ]
        connected = perf_counter_ns()
        send(b, path + "/revisions", SUBMIT, status=202)
        assert [next(lines), next(lines)] == ["id: 2", "event: timeline_event"]
        assert json.loads(next(lines).removeprefix("data: "))["task_sequence"] == 2
        assert next(lines) == ""
        before = perf_counter_ns()
        send(
            b,
            "_sandbox/access",
            dict(user_id="wang", task_id=uid, revoked=True, can_read_material=False),
            "ops",
        )
        returned = perf_counter_ns()
        frame = list(lines)
        eof = perf_counter_ns()
        assert (
            len(frame) == 4
            and frame[1] == "event: permission_invalidated"
            and frame[3] == ""
        )
        data = json.loads(frame[2].removeprefix("data: "))
        assert set(data) == {"type", "task_id", "reason_code", "occurred_at"}
        assert data["reason_code"] == "PERMISSION_REVOKED" and data["task_id"] == uid
    for url in (path, path + "/test-reports", events):
        result = a.get(url, headers=cursor if url == events else owner)
        assert result.status_code == 403
        assert result.json()["error"]["code"] == "PERMISSION_REVOKED"
    assert b.get(other, headers=owner).status_code == 200
    print(
        json.dumps(
            dict(
                task=uid,
                listeners=listeners,
                connect_ms=(connected - start) / 1e6,
                revoke_ms=(returned - before) / 1e6,
                revoke_to_eof_ms=(eof - before) / 1e6,
                statuses=[403, 403, 403],
                other=200,
            )
        )
    )
