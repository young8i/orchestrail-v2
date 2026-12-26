"""Wave 3A invariants independent of API response projections."""

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from orchestrail_v2.api import pilot
from orchestrail_v2.persistence import models as m


def test_pilot_contract():
    schema = json.loads(Path("contracts/openapi.json").read_text())
    assert schema["info"]["version"] == "2.3"
    root = "/v2/tasks/{task_id}/"
    delivery = root + "deliveries/{delivery_id}/"
    routes = {
        delivery + suffix: "post"
        for suffix in (
            "stop",
            "repos/{repo_key}/reconcile",
            "terminate-partial",
            "refresh-merge-status",
        )
    }
    routes.update(
        {
            root + suffix: "post"
            for suffix in (
                "delivery-preflight",
                "deliveries/execute",
                "acceptance-service/restart",
                "reopen",
            )
        }
    )
    routes["/v2/decisions/{decision_id}/resolve"] = "post"
    routes.update({root + suffix: "get" for suffix in ("acceptance-workspace", "retention")})
    for path, verb in routes.items():
        spec = schema["paths"][path][verb]
        if verb == "post":
            assert any(a["name"] == "Idempotency-Key" and a["required"] for a in spec["parameters"])
        assert spec["security"]
    for path in schema["paths"]:
        assert "deploy" not in path and ("/merge" not in path and "-merge" not in path or path.endswith("refresh-merge-status"))
    codes = {
        "403": "ACCEPTANCE_ACCESS_MISSING REOPEN_PERMISSION_DENIED EVIDENCE_RETENTION_EXPIRED",
        "409": "APPROVAL_EXPIRED_24H TARGET_BRANCH_ADVANCED STOP_REQUIRES_RECONCILIATION PARTIAL_DELIVERY_UNRECONCILED PREVIOUS_MR_EXTERNAL_COMMITS PREVIOUS_MR_STATE_UNKNOWN",
        "422": "REAL_DELIVERY_NOT_ENABLED DELIVERY_RESULT_UNKNOWN ACCEPTANCE_MR_NOT_VERIFIED SNAPSHOT_RESTORE_UNAVAILABLE UNMERGED_MR_DEPENDENCY_REQUIRED",
    }
    for status, names in codes.items():
        assert set(names.split()) <= set(schema["x-error-codes"][status])


def test_exact_approval_boundary(monkeypatch):
    issued = m.utcnow()
    decision = SimpleNamespace(
        id="approval",
        resolution={"approved_at": issued.isoformat()},
        expires_at=issued + timedelta(hours=25),
    )
    monkeypatch.setattr(m, "utcnow", lambda: issued + timedelta(hours=24, microseconds=-1))
    pilot.check_time(decision)
    monkeypatch.setattr(m, "utcnow", lambda: issued + timedelta(hours=24))
    with pytest.raises(HTTPException) as error:
        pilot.check_time(decision)
    assert error.value.status_code == 409 and error.value.detail["code"] == "APPROVAL_EXPIRED_24H"
