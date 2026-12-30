"""Verify the real acceptance projection using only existing local-pilot synthetic data."""

import pytest

from orchestrail_v2.api import lab, lifecycle
from orchestrail_v2.persistence import models as m
from orchestrail_v2.workspace import registry
from test_wave3_delivery import Pilot, api as fixture, isolated as isolated

api = fixture


@pytest.mark.parametrize("mode", [registry.HEADLESS, registry.MANAGED])
def test_acceptance_workspace(api, mode):
    pilot = Pilot(api)
    pilot.approve()
    pilot.execute()
    first = pilot.workspace()
    assert first["preview_mode"] == registry.MANAGED
    assert all(r["target_branch"] == "main" for r in first["repositories"])
    if mode == registry.MANAGED:
        assert first["preview_service"]["preview_path"]
        return
    with pilot.factory.begin() as db:
        task = db.get(m.TaskRow, first["task_id"])
        delivery = db.get(m.DeliveryRow, first["delivery_id"])
        run = db.get(m.Execution, first["run_id"])
        # Simulate an already-verified headless delivery at the R-2 boundary.
        run.data = dict(run.data, preview_mode=mode, registry_binding="fixture")
        old = db.get(m.TestServiceLeaseRow, delivery.context["lease"])
        lifecycle.stop(db, old)
        lease = lifecycle.provision(db, task, delivery)
        assert lease.id not in lab.SERVERS
        assert lease.ready_at is None and lease.expires_at is None
    current = pilot.workspace()
    assert current["preview_mode"] == mode and current["can_submit_acceptance"]
    assert current["access_checks"]["preview_service_accessible"]
    assert current["preview_service"]["status"] == "NOT_APPLICABLE"
    assert current["preview_service"]["preview_path"] is None
    assert current["preview_service"]["remaining_seconds"] == 0
    assert not current["preview_service"]["can_restart"]
    url = "http://testserver/preview/" + current["preview_service"]["lease_id"] + "/"
    assert api.get(url, headers={"X-Actor-Id": "wang"}).status_code == 404
