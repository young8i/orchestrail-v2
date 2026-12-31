import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, text

from orchestrail_v2.api.errors import CODES, fail

BASE = "42ba44c62d0d0a4532e347df5d19497aaf0dff6e"
NEW = {
    "COMMAND_NOT_ALLOWED": 422,
    "COMMAND_TIMEOUT": 503,
    "ENV_COMMAND_ERROR": 503,
    "COMMAND_PROFILE_MISSING": 422,
    "GITLAB_HTTP_POLICY_VIOLATION": 422,
    "REAL_REPO_MIRROR_UNAVAILABLE": 503,
    "REPO_TARGET_BRANCH_INVALID": 422,
}


ONBOARDING = {
    "PROTECTED_PROJECT_IMMUTABLE": 403,
    "PROJECT_ID_ALREADY_EXISTS": 409,
    "STALE_PROJECT_CONFIG_VERSION": 409,
    "PROJECT_HAS_ACTIVE_RUNS": 409,
    "INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED": 422,
    "CREDENTIAL_REUSE_FORBIDDEN": 422,
    "PROJECT_VERIFY_REQUIRED": 422,
    "ADMIN_PROBE_RATE_LIMITED": 429,
    "CREDENTIAL_VAULT_UNAVAILABLE": 503,
}


def test_contract_delta():
    old = json.loads(subprocess.check_output(["git", "show", BASE + ":contracts/openapi.json"]))
    new = json.loads(Path("contracts/openapi.json").read_text())
    assert len(old["paths"]) == 61 and len(new["paths"]) == 70
    assert set(new["paths"]) - set(old["paths"]) == {
        "/v2/projects",
        "/v2/tasks/{task_id}/command-logs/{artifact_id}",
        "/v2/admin/projects",
        "/v2/admin/projects/{project_id}",
        "/v2/admin/projects/{project_id}/credentials/rotate",
        "/v2/admin/projects/{project_id}/verify",
        "/v2/admin/projects/{project_id}/remote-inspect",
        "/v2/admin/projects/_draft/remote-inspect",
        "/v2/admin/projects/{project_id}/lifecycle",
    }
    for path in new["paths"].keys() - old["paths"].keys():
        if path.startswith("/v2/admin/projects"):
            verbs = {"/v2/admin/projects": {"get", "post"},
                     "/v2/admin/projects/{project_id}": {"get", "patch"}}.get(path, {"post"})
            assert set(new["paths"][path]) == verbs
            assert all(op["security"] for op in new["paths"][path].values())
            continue
        assert set(new["paths"][path]) == {"get"}
        assert new["paths"][path]["get"]["security"]
    for path, methods in old["paths"].items():
        for method, spec in methods.items():
            current = new["paths"][path][method]
            for field in ("security", "operationId", "requestBody", "parameters", "x-sse-events"):
                assert current.get(field) == spec.get(field)
    for name in (
        "RepoTopology",
        "RepoRole",
        "GitTransportPolicy",
        "WorkspaceKind",
        "PreviewMode",
        "NodeOsFamily",
        "CommandSlot",
        "CommandStepStatus",
    ):
        assert new["components"]["schemas"][name]["enum"]
    assert len(old["components"]["schemas"]) == 169
    for name, before in old["components"]["schemas"].items():
        after = new["components"]["schemas"][name]
        assert set(before.get("required", [])) == set(after.get("required", []))
        for key, prop in before.get("properties", {}).items():
            if (name, key) != ("Error", "code"):
                assert prop == after["properties"][key], (name, key)
    codes = {
        code: int(status) for status, values in old["x-error-codes"].items() for code in values
    }
    assert len(codes) == 49 and codes.keys().isdisjoint(NEW)
    assert len(codes | NEW) == 56 and (codes | NEW).keys().isdisjoint(ONBOARDING)
    assert {code: s for s, values in CODES.items() for code in values} == codes | NEW | ONBOARDING


@pytest.mark.parametrize("code,status", NEW.items())
def test_error_policy(code, status):
    with pytest.raises(HTTPException) as exc:
        fail(status, code, counts_against_fix_limit=True)
    assert exc.value.status_code == status
    assert exc.value.detail["code"] == code
    assert exc.value.detail["retryable"] is (status == 503)
    assert exc.value.detail["details"]["counts_against_fix_limit"] is False


@pytest.mark.parametrize("pg", [False, True])
def test_registry_roundtrip(request, tmp_path, pg):
    if pg:
        engine, env = request.getfixturevalue("cluster")
        assert engine.dialect.server_version_info[:2] == (16, 16)
    else:
        url = "sqlite:///" + str(tmp_path / "test.db")
        engine = create_engine(url)
        env = dict(os.environ, ORCHESTRAIL_DATABASE_URL=url)

    def migrate(action, version=None):
        subprocess.run(
            [sys.executable, "-m", "alembic", action, *([version] if version else [])],
            check=True,
            env=env,
            capture_output=True,
        )
        if version and version != "base":
            with engine.connect() as conn:
                assert conn.scalar(text("select version_num from alembic_version")) == version

    def current():
        with engine.connect() as conn:
            return json.loads(
                conn.scalar(text("select repos_json from projects where id='mall-core'"))
            )

    if pg:
        migrate("downgrade", "base")
    migrate("upgrade", "0001")
    rows = [
        dict(repo_key=key, target_branch="main", node="runner-sh-02", status=status)
        for key, status in (
            ("order-api", "READY"),
            ("shop-web", "READY"),
            ("mall-gateway", "INTEGRATION_ONLY"),
        )
    ]
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into projects(id, org_id, name, policy_version, policy_updated_at, "
                "readiness_status, repos_json, checks_json) values "
                "('mall-core','org','template','v1',CURRENT_TIMESTAMP,'READY',:rows,'[]')"
            ),
            dict(rows=json.dumps(rows)),
        )
    migrate("upgrade", "0007")
    first = current()
    assert len(first) == 3 and all(row["workspace_kind"] == "SANDBOX_TEMPLATE" for row in first)
    assert first[2]["repo_role"] == "INTEGRATION_ONLY" and first[0]["repo_role"] == "MODIFIABLE"
    for old, new in zip(rows, first, strict=True):
        assert old.items() <= new.items() and old["target_branch"] == new["default_target_branch"]
        assert old["node"] == new["node_selector"] and new["remote_origin"] is None
    migrate("downgrade", "0001")
    assert current() == rows
    migrate("upgrade", "0007")
    assert current() == first
    migrate("upgrade", "0008")
    migrate("upgrade", "0009")
    migrate("check")
    migrate("downgrade", "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    migrate("upgrade", "0007")
    migrate("upgrade", "0008")
    migrate("upgrade", "0009")
    migrate("check")
    if not pg:
        engine.dispose()
