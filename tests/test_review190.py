"""Offline only, no real identity, token, object store or pilot database."""

from types import SimpleNamespace
import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from sqlalchemy import select
from orchestrail_v2.api import auth, lab
from orchestrail_v2.infra import review190
from orchestrail_v2.persistence import models as m
from test_wave2 import Run, api as fixture, isolated as isolated

api = fixture


def test_scoped_read(api, monkeypatch):
    run = Run(api)
    marker = "OT190-SYNTH-" + "a" * 32 + "12345678"
    monkeypatch.setattr(lab, "probe", lambda url: (True, marker.encode(), b"clean"))
    run.tick(2)
    task = run.path.split("/")[-1]
    service = SimpleNamespace(
        state=SimpleNamespace(session_factory=run.factory, sandbox=False)
    )
    with run.factory.begin() as db:
        db.get(m.TaskRow, task).title = "mn01 G3 190-2471"
        row = db.scalar(
            select(m.ArtifactRow).filter_by(
                run_id=run.id, sanitization_status="QUARANTINED"
            )
        )
        key = row.id
        user = db.get(m.UserRow, "security")
        user.oidc_issuer = "https://fixture.invalid"
        user.oidc_subject = "fixture-reviewer"

        def login(who):
            response = Response()
            auth.issue(db, who, response, True)
            return response.headers["set-cookie"].split(";")[0]

        security = login("security")
        owner = login("wang")
    for tid, who in ((review190.FIRST, "security"), (task, "wang")):
        with pytest.raises(ValueError):
            review190.scoped(service, tid, key, who)
    url = "/v2/quarantine/" + key
    with TestClient(
        review190.scoped(service, task, key, "security"),
        base_url="https://fixture.invalid",
    ) as client:
        assert client.get(url).status_code == 401
        headers = {"cookie": security}
        for result in (
            client.get(url, headers={"cookie": owner}),
            client.get(url + "?copy=true", headers=headers),
            client.get(url, headers={**headers, "X-Actor-Id": "security"}),
            client.get(url + "0", headers=headers),
            client.post(url, headers=headers),
            client.get("/check", headers=headers),
            client.put("/ingest/" + key, headers=headers),
        ):
            assert result.status_code == 403 and marker not in result.text
            assert result.headers["cache-control"] == "no-store"
        result = client.get(url, headers=headers)
        assert (
            result.status_code == 200 and result.headers["cache-control"] == "no-store"
        )
        assert result.json()["restricted_preview_text"] == marker
        with run.factory.begin() as db:
            logs = list(
                db.scalars(
                    select(m.AuditRow).filter_by(task_id=task, action="quarantine-read")
                )
            )
            assert len(logs) == 1 and logs[0].record == {"artifact_id": key}
            db.get(m.TaskRow, task).title = "not in scope"
        assert client.get(url, headers=headers).status_code == 403
