"""Explicit mn01 only, in-process TestClient with disposable SQLite and local bare Git."""

from datetime import timedelta
import json
import os
from test_wave3_delivery import Pilot, isolated as isolated, api as fixture
from orchestrail_v2.persistence import models as m
from orchestrail_v2.infra.runtime import DockerRuntimeAdapter, docker
from orchestrail_v2.api.control import as_utc

api = fixture
IMAGE = "sha256:413bab3bc2e1bc14f71d29c71d145ea22d68feec25963f766508908417faec71"


def test_preview(api, monkeypatch):
    assert not any(
        k.startswith(
            (
                "ORCHESTRAIL_GITLAB",
                "ORCHESTRAIL_DATABASE",
                "ORCHESTRAIL_OIDC",
                "ORCHESTRAIL_MINIO",
            )
        )
        for k in os.environ
    )
    assert api.app.state.session_factory.kw["bind"].dialect.name == "sqlite"
    pilot = Pilot(api)
    pilot.approve()
    active = []
    original = DockerRuntimeAdapter.serve

    def track(self, *args, **kwargs):
        assert self.net == "net-run-" + pilot.id
        if not kwargs.get("existing"):
            assert (
                self.name
                not in docker("ps", "-a", "--format", "{{.Names}}").splitlines()
            )
            assert (
                self.net
                not in docker("network", "ls", "--format", "{{.Name}}").splitlines()
            )
            active.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DockerRuntimeAdapter, "serve", track)
    monkeypatch.setenv("ORCHESTRAIL_DOCKER_IMAGE", IMAGE)

    def get(row):
        return api.get(
            "http://testserver" + row["preview_path"] + "api/order",
            headers={"X-Actor-Id": "wang"},
        )

    def check(row):
        a = active[-1]
        assert a.name == "preview-" + row["lease_id"]
        assert (
            docker("inspect", "--format", "{{.Config.User}}", a.name) == "65534:65534"
        )
        assert (
            docker("network", "inspect", "--format", "{{.Driver}}", a.net) == "bridge"
        )
        r = get(row)
        assert r.status_code == 200 and r.json() == {"status": "paid"}
        print(
            json.dumps(
                dict(
                    task=pilot.path,
                    network=a.net,
                    lease=row["lease_id"],
                    ref=row["snapshot_manifest_ref"],
                    hash=row["tested_commits_hash"],
                    status=r.status_code,
                    uid=65534,
                )
            )
        )
        return r.content

    try:
        pilot.execute()
        w = pilot.workspace()
        old = w["preview_service"]
        first = check(old)
        print(
            json.dumps(
                {row["repo_key"]: row["tested_commit"] for row in w["repositories"]}
            )
        )
        with pilot.factory() as db:
            lease = db.get(m.TestServiceLeaseRow, old["lease_id"])
            assert lease.expires_at - lease.ready_at == timedelta(days=1)
            boundary = as_utc(lease.expires_at)
        monkeypatch.setattr(m, "utcnow", lambda: boundary)
        pilot.tick()
        assert get(old).status_code == 404
        assert (
            active[0].name
            not in docker("ps", "-a", "--format", "{{.Names}}").splitlines()
        )
        print("T+86400 container absent, HTTP 404")

        def restart(status):
            return pilot.post(
                "acceptance-service/restart",
                previous_lease_id=old["lease_id"],
                status=status,
            )

        with pilot.factory.begin() as db:
            p = db.get(m.ProjectRow, "mall-core")
            p.admission = dict(p.admission, shared_external_db=True)
        assert restart(422)["error"]["code"] == "SNAPSHOT_RESTORE_UNAVAILABLE"
        key = old["snapshot_manifest_ref"].removeprefix("snap://")
        with pilot.factory.begin() as db:
            p = db.get(m.ProjectRow, "mall-core")
            p.admission = dict(p.admission, shared_external_db=False)
            snap = db.get(m.PilotRecord, key)
            intact = snap.data
            snap.data = dict(intact, manifest=dict(intact["manifest"], commits={}))
        assert restart(422)["error"]["code"] == "SNAPSHOT_RESTORE_UNAVAILABLE"
        assert len(active) == 1 and get(old).status_code == 404
        print("shared=422 damaged=422 SNAPSHOT_RESTORE_UNAVAILABLE")
        with pilot.factory.begin() as db:
            db.get(m.PilotRecord, key).data = intact
        new = restart(200)
        assert new["snapshot_manifest_ref"] == old["snapshot_manifest_ref"]
        assert new["tested_commits_hash"] == old["tested_commits_hash"]
        assert first == check(new) and get(old).status_code == 404
    finally:
        for a in reversed(active):
            a.stop()
            assert (
                a.name not in docker("ps", "-a", "--format", "{{.Names}}").splitlines()
            )
            assert (
                a.net
                not in docker("network", "ls", "--format", "{{.Name}}").splitlines()
            )
        print("cleaned", len(active))
