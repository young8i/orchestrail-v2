"""Fresh, prefix-free synthetic sentinels. Never interpolate a marker in assertion failures."""

import hashlib
import json
import logging
import secrets
from uuid import uuid4

import pytest
from sqlalchemy import select

from orchestrail_v2.api import control
from orchestrail_v2.api.project_onboarding_schemas import CreateProject
from orchestrail_v2.persistence import models as m
from test_web_project_onboarding import (
    BASE, PATH, PROJECT, get, inspection, installation, lifecycle, project, rotation, send, web as site,
)

web = site


def scan(values, *surfaces):
    data = "\n".join(map(str, surfaces))
    for value in values:
        if value in data or any(value[i:i+8] in data for i in range(len(value)-7)):
            pytest.fail("write-only material escaped", pytrace=False)
        for digest in (hashlib.sha256, hashlib.sha1, hashlib.md5):
            if digest(value.encode()).hexdigest() in data.lower():
                pytest.fail("derived marker escaped", pytrace=False)


def dump(db):
    return [tuple(row) for table in m.Base.metadata.sorted_tables for row in db.execute(select(table))]


@pytest.fixture(scope="module")
def guards(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        with installation(tmp_path_factory.mktemp("guards"), patch) as w:
            yield w


@pytest.mark.parametrize("role", ["delivery_token", "observer_token"])
@pytest.mark.parametrize("field", ["key", "name", "argv", "reason", "nested", "extra", "short", "path"])
@pytest.mark.parametrize("offset", range(20))
def test_no_opaque_fragment(guards, role, field, offset, caplog, capsys):
    """Cover every offset of a 27-character opaque value across eight input surfaces."""
    caplog.set_level(logging.DEBUG)
    data = project()
    marker = secrets.token_urlsafe(20)
    assert len(marker) == 27
    data["repos"][0][role] = marker
    fragment = marker[offset:offset+8]
    key = uuid4().hex
    if field == "key":
        key = "opaque-" + fragment + "-" + key
    elif field == "name":
        data["name"] += fragment
    elif field == "argv":
        data["command_profile"]["steps"][0]["argv"].append("-Dfile=" + fragment)
    elif field == "reason":
        data["change_reason"] += fragment
    elif field == "nested":
        data["command_profile"]["steps"][1]["reviewed_files"][fragment] = "0"*64
    elif field == "extra":
        data["repos"][0][fragment] = marker
    elif field == "short":
        data["repos"][0][role] = fragment
    else:
        data["repos"][0]["project_path"] = "lab/" + fragment
    res = guards.client.post(BASE, json=data, headers={"X-Actor-Id": "admin", "Idempotency-Key": key})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "ADMISSION_BLOCKED"
    with guards.factory() as db:
        assert not db.get(m.ProjectRow, PROJECT)
        assert not db.scalar(select(m.AuditRow).filter_by(action="onboard-create"))
        assert not db.scalar(select(m.OperationRow).filter_by(action="onboard-create"))
    assert not list(guards.root.iterdir()) and not guards.upstream.calls
    scan([marker], res.text, res.headers, caplog.text, capsys.readouterr())


def test_no_material_in_persistent_surfaces(web, caplog, capsys, monkeypatch):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(control.Write, "run", lambda *a, **k: pytest.fail("generic write used"))
    data = project()
    data["repos"][0]["delivery_token"] = "glpat-" + secrets.token_urlsafe(54)
    row = data["repos"][0]
    change = rotation()
    values = [r[k] for r in (row, change["rotations"][0]) for k in ("delivery_token", "observer_token")]
    model = CreateProject.model_validate(data)
    expected = model.model_dump(mode="json")
    scan(values, model, repr(model), model.model_dump_json(), expected)
    web.upstream.add(data)
    out = [send(web, BASE+"/_draft/remote-inspect", inspection(data))]
    out.append(send(web, BASE, data, 201, key="registration"))
    # A different pair with the same public fields replays the original operation.
    assert out[-1] == send(web, BASE, project(), 201, key="registration")
    out.append(send(web, PATH+"/remote-inspect", inspection(data, False)))
    out.append(send(web, PATH+"/verify", {}))
    out.append(send(web, PATH+"/credentials/rotate", change))
    out.append(get(web, PATH))
    out.append(send(web, PATH+"/lifecycle", lifecycle("WITHDRAW", 2, confirm_project_id=PROJECT)))
    with web.factory() as db:
        receipt = db.get(m.OperationRow, ("org-1", "registration"))
        assert receipt.payload_hash == control.fingerprint(expected)
        audit = db.get(m.AuditRow, ("org-1", "registration"))
        assert audit.record["parameters"] == {k: v for k, v in expected.items() if k != "ca_bundle_pem"}
        assert audit.record["parameters"]["repos"][0]["delivery_token_id"] == 51
        surfaces = dump(db)
    assert not list(web.root.iterdir())
    files = [p.read_bytes() for p in web.root.parent.rglob("*") if p.is_file()]
    scan(values, out, surfaces, files, caplog.text, capsys.readouterr())
    public = json.dumps([out, surfaces], default=str)
    for field in ("delivery_token", "observer_token", "token_length", "token_hash", "fingerprint"):
        assert '"' + field + '"' not in public
    # Destroyed material leaves no historical marker or ban.
    send(web, BASE, dict(data, project_id="second-clinic"), 201)


@pytest.mark.parametrize("fault", ["remote-name", "redirect", "exception", "json", "auth", "body", "client-key"])
def test_failed_probes_and_rotation(web, fault, caplog, capsys):
    import httpx

    caplog.set_level(logging.DEBUG)
    data = project()
    marker = data["repos"][0]["observer_token"]
    web.upstream.add(data)

    def upstream(req):
        logging.getLogger("httpcore.http11").debug("%s", marker)
        if fault == "redirect":
            return httpx.Response(307, headers={"Location": "https://invalid/" + marker})
        if fault == "exception":
            raise httpx.ReadTimeout(marker)
        if fault == "auth":
            return httpx.Response(401, headers={"WWW-Authenticate": marker})
        return httpx.Response(200, content=marker.encode())

    if fault == "remote-name":
        key = (marker, "projects/1/protected_branches?per_page=100")
        web.upstream.routes[key][0]["name"] = marker
    elif fault not in ("client-key", "body"):
        web.upstream.failure = upstream
    body = inspection(data)
    if fault == "body":
        body["draft_connection"]["delivery_token"] = marker[:10]
    result = send(web, BASE+"/_draft/remote-inspect", body, 422,
                  key="partial-"+marker[-9:] if fault == "client-key" else None)
    send(web, BASE, data, 201)
    other = rotation()
    other["reason"] = marker[:8]
    rejected = send(web, PATH+"/credentials/rotate", other, 422)
    with web.factory() as db:
        scan([marker], result, rejected, dump(db), caplog.text, capsys.readouterr())
