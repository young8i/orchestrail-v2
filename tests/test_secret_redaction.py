"""Offline diagnostic boundaries. Failures report categories, never captured content."""

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrail_v2.ai.drivers import live
from orchestrail_v2.delivery.builtin_gitlab import DeliverySafetyError
from orchestrail_v2.infra import gitlab, preflight, review, runtime, storage

ACCESS = Path(__file__).resolve().parents[1] / "deploy/mn01/access"
PERSON = "synthetic_mapping_principal"
UID = 853920714
KEYS = (
    "ORCHESTRAIL_GITLAB_TOKEN_ORDER_API",
    "ORCHESTRAIL_GITLAB_OBSERVER",
    "CLEAN_ACCESS_KEY",
    "CLEAN_SECRET_KEY",
    "QUARANTINE_ACCESS_KEY",
    "QUARANTINE_SECRET_KEY",
    "ORCHESTRAIL_OIDC_STATE_SECRET",
    "ORCHESTRAIL_OIDC_CLIENT_SECRET",
    "ORCHESTRAIL_AI_API_KEY",
    "COOKIE",
    "PASSWORD",
)
# Distinctive two-character boundaries also catch longer prefixes, suffixes and
# arbitrary separators. Vary lengths independently of the visible status data.
FAKES = {
    k: f"~{c}fake" + "X" * (2167 + i) + f"end{c}~"
    for i, (k, c) in enumerate(zip(KEYS, "ABCDEFGHIJK", strict=True))
}


def safe(*outputs):
    text = "\n".join(map(str, outputs))
    if not text.strip():
        pytest.fail("missing diagnostic", pytrace=False)
    if PERSON in text or str(UID) in text:
        pytest.fail("identity mapping", pytrace=False)
    for value in FAKES.values():
        if value[:2] in text or value[-2:] in text:
            pytest.fail("credential fragment", pytrace=False)
        if re.search(rf"(?<![.\w]){len(value)}(?!\w)", text):
            pytest.fail("credential length", pytrace=False)
        for digest in (hashlib.sha256, hashlib.sha1, hashlib.md5):
            if digest(value.encode()).hexdigest() in text.lower():
                pytest.fail("credential digest", pytrace=False)


def failure(exc):
    return "".join(traceback.format_exception(exc)) + repr(exc) + repr(vars(exc))


@pytest.fixture
def isolated(monkeypatch, tmp_path, caplog, capsys):
    monkeypatch.syspath_prepend(str(ACCESS))
    caplog.set_level(logging.INFO)
    project = dict(id=17, bot=21, token_id=22, path="demo/order-api")
    env = dict(
        PATH=os.environ["PATH"],
        HOME=str(tmp_path),
        TMPDIR=str(tmp_path),
        ORCHESTRAIL_GITLAB_BASE_URL="https://git.invalid",
        ORCHESTRAIL_GITLAB_PROJECTS=json.dumps({"order-api": project}),
        ORCHESTRAIL_GITLAB_USERS=json.dumps({PERSON: UID}),
        ORCHESTRAIL_AI_EXECUTOR="openai_compat",
        ORCHESTRAIL_AI_MODEL="fixture",
        ORCHESTRAIL_AI_BASE_URL="https://model.invalid",
        ORCHESTRAIL_OIDC_ISSUER="https://issuer.invalid",
        ORCHESTRAIL_OIDC_CLIENT_ID="fixture",
        ORCHESTRAIL_OIDC_CALLBACK_URL="https://app.invalid/v2/auth/oidc/callback",
        ORCHESTRAIL_MINIO="s3.invalid",
        ORCHESTRAIL_REVIEW_SOCKET=str(tmp_path / "review.sock"),
        ORCHESTRAIL_DOCKER_IMAGE="sha256:" + "a" * 64,
        ORCHESTRAIL_DATABASE_URL="postgresql+psycopg://db:"
        + FAKES["PASSWORD"]
        + "@db.invalid/db",
    )
    env.update({k: FAKES[k] for k in KEYS if k.startswith(("CLEAN_", "ORCHESTRAIL_"))})
    # Use one undo stack for the mapping and every setenv/delenv in a test.
    monkeypatch.setattr(os, "environ", env)

    def capture(*extra):
        captured = capsys.readouterr()
        safe(captured.out, captured.err, caplog.text, *extra)
        return captured

    return capture


def sandbox():
    with patch.dict(os.environ, {"ORCHESTRAIL_DATABASE_URL": "sqlite://"}, clear=True):
        from orchestrail_v2.api.app import create_app

    return create_app("sqlite://", env="test", allow_sandbox_auth=True)


def test_invalid_cli_arguments(isolated, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["preflight", "--token", FAKES[KEYS[0]]])
    with pytest.raises(SystemExit) as caught:
        preflight.main()
    assert caught.value.code == 2 and "usage" in isolated().err


def test_health_and_admin_auth(isolated, monkeypatch):
    def offline():
        raise RuntimeError(repr(FAKES))

    monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
    for name in ("ai_executor", "minio"):
        mode, keys, _ = preflight.PROBES[name]
        monkeypatch.setitem(preflight.PROBES, name, (mode, keys, offline))
    app = sandbox()
    with TestClient(app) as client:
        path = "/v2/admin/infra-readiness"
        denied = client.get(
            path, headers={"Cookie": "orchestrail_session=" + FAKES["COOKIE"]}
        )
        forbidden = client.get(path, headers={"X-Actor-Id": "wang"})
        report = client.get(path, headers={"X-Actor-Id": "ops"})
        health = client.get("/v2/health")
    isolated(*(r.text for r in (denied, forbidden, report, health)))
    assert (denied.status_code, forbidden.status_code, report.status_code) == (
        401,
        403,
        200,
    )
    assert health.json()["status"] == "ok"
    components = report.json()["components"]
    assert len(components) == 8
    assert components["gitlab"]["status"] == "NOT_CONFIGURED"
    assert components["minio"]["status"] == "UNREACHABLE"


def test_api_failure_is_not_reraised_to_server(isolated, monkeypatch):
    from orchestrail_v2.node import registry

    def broken(*args):
        raise RuntimeError(FAKES["COOKIE"])

    monkeypatch.setattr(registry, "health", broken)
    with TestClient(sandbox()) as client:
        response = client.get("/v2/health")
    isolated(response.text)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


def test_review_failure_and_role_separation(isolated, monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_STORAGE_ROLE", "review")
    monkeypatch.setenv("ORCHESTRAIL_DATABASE_URL", "sqlite://")
    for key in KEYS[4:6]:
        monkeypatch.setenv(key, FAKES[key])
    with pytest.raises(ValueError):
        storage.identity()
    for key in KEYS[2:4]:
        monkeypatch.delenv(key)
    seen = []

    def unavailable(endpoint, **kwargs):
        seen.append(
            (kwargs["access_key"], kwargs["secret_key"])
            == (FAKES[KEYS[4]], FAKES[KEYS[5]])
        )
        raise RuntimeError(repr(kwargs))

    monkeypatch.setattr(storage, "Minio", unavailable)
    with TestClient(review.create(), base_url="http://review") as client:
        blocked = client.get("/check", headers={"cookie": FAKES["COOKIE"]})
        result = client.get("/check")
    isolated(blocked.status_code, result.status_code, result.text)
    assert seen == [True] and blocked.status_code == 403 and result.status_code == 503


def test_gitlab_http_log_and_error(isolated, monkeypatch):
    seen = []

    def reply(request):
        seen.append(request.headers["PRIVATE-TOKEN"] == FAKES[KEYS[1]])
        return httpx.Response(403)

    client = gitlab.LiveGitLab()
    client.http.close()
    with httpx.Client(transport=httpx.MockTransport(reply), trust_env=False) as http:
        client.service._http = http
        with pytest.raises((httpx.HTTPStatusError, ValueError)) as caught:
            client.get("order-api", "users/" + str(client.users[PERSON]), observer=True)
    assert seen == [True]
    isolated(failure(caught.value))


def test_config_representations_and_functional_values(isolated):
    client = gitlab.LiveGitLab()
    with client.http:
        opts = live.gateway()
        headers = client.service._gitlab_headers("order-api")
        assert opts["headers"]["Authorization"].endswith(FAKES[KEYS[8]])
        assert headers["PRIVATE-TOKEN"] == FAKES[KEYS[0]]
        assert client.users[PERSON] == UID
        isolated(repr(opts), repr(headers), repr(client.protection), repr(client.users))


def test_git_head_mismatch(isolated, monkeypatch):
    client = gitlab.LiveGitLab()
    with client.http:
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *a, **k: SimpleNamespace(
                returncode=0, stdout=FAKES["PASSWORD"], stderr=FAKES["COOKIE"]
            ),
        )
        with pytest.raises(DeliverySafetyError, match="不一致") as caught:
            client.service._verify_exact_local_head(".", "a" * 40)
    isolated(failure(caught.value))


@pytest.mark.parametrize("which", ["git", "docker"])
def test_child_timeout(isolated, monkeypatch, tmp_path, which):
    client = gitlab.LiveGitLab()
    calls = []

    def timeout(cmd, **kwargs):
        if "config" in cmd:
            return SimpleNamespace(stdout="core.bare")
        calls.append(
            kwargs["env"].get("ORCHESTRAIL_GIT_TOKEN")
            == (FAKES[KEYS[0]] if which == "git" else None)
        )
        raise subprocess.TimeoutExpired(
            [*cmd, FAKES["PASSWORD"]], 2, output=FAKES["COOKIE"], stderr=repr(FAKES)
        )

    with client.http:
        monkeypatch.setattr(subprocess, "run", timeout)
        with pytest.raises(subprocess.TimeoutExpired) as caught:
            if which == "git":
                client.service.fetch_main(tmp_path, "order-api")
            else:
                runtime.docker("version")
    assert calls == [True]
    isolated(failure(caught.value))
    assert caught.value.__context__ is None


def test_invalid_database_config(isolated):
    with patch.dict(os.environ, {"ORCHESTRAIL_DATABASE_URL": "sqlite://"}, clear=True):
        from orchestrail_v2.api.app import create_app

        with pytest.raises(ValueError) as caught:
            create_app("postgresql+psycopg://db.invalid:" + FAKES["PASSWORD"] + "/db")
    isolated(failure(caught.value))


def test_configured_probes_missing_invalid_and_upstream(isolated, monkeypatch):
    calls = []

    def minio(endpoint, **kwargs):
        calls.append(
            (kwargs["access_key"], kwargs["secret_key"])
            == (FAKES[KEYS[2]], FAKES[KEYS[3]])
        )
        raise RuntimeError(repr(kwargs))

    def fail_http(*args, **kwargs):
        calls.append(True)
        raise RuntimeError(repr(FAKES))

    monkeypatch.setattr(storage, "Minio", minio)
    monkeypatch.setattr(httpx.Client, "get", fail_http)
    monkeypatch.setattr(httpx, "get", fail_http)
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_USERS", PERSON)
    monkeypatch.delenv("ORCHESTRAIL_DATABASE_URL")
    monkeypatch.delenv("ORCHESTRAIL_DOCKER_IMAGE")
    data = preflight.report()
    isolated(json.dumps(data))
    assert calls == [True] * 3
    assert data["gitlab"]["status"] == "DEGRADED"
    assert data["postgres"]["status"] == "NOT_CONFIGURED"
    assert all(
        data[k]["status"] == "UNREACHABLE" for k in ("oidc", "minio", "ai_executor")
    )


def test_browser_and_engineer_failures(isolated, monkeypatch, tmp_path):
    from orchestrail_v2.ai.drivers import engineer_trace as trace
    from orchestrail_v2.browser.ego_lite import Installation
    from orchestrail_v2.browser.port import BrowserBlock

    def fail_child(*args, **kwargs):
        return SimpleNamespace(returncode=1, stdout=FAKES["COOKIE"], stderr=repr(FAKES))

    monkeypatch.setattr(subprocess, "run", fail_child)
    with pytest.raises(BrowserBlock) as caught:
        Installation(tmp_path / "cli", tmp_path, tmp_path, PERSON).invoke("check")
    assert caught.value.code == "EGO_LITE_UNAVAILABLE"
    with trace.capture(diagnose=True) as diagnostic:
        with trace.stage("CONTRACT"):
            trace.contract(
                rules=True, config=FAKES, role=True, environment=FAKES, arguments=True
            )
        with trace.stage("RUN"):
            classifier = trace.stderr_classifier()
            classifier.feed((repr(FAKES) + "\n").encode())
            trace.finish_stderr(classifier)
    isolated(repr(diagnostic), failure(caught.value))
    assert diagnostic.rows[0]["config"] == 1 and diagnostic.rows[1]["result"] == "OK"


def test_invalid_mapping_has_no_raw_exception_payload(isolated, monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_USERS", PERSON)
    with pytest.raises(ValueError) as caught:
        gitlab.LiveGitLab()
    isolated(failure(caught.value))
    assert caught.value.__context__ is None


def test_gitlab_log_isolation(isolated, caplog):
    from concurrent.futures import ThreadPoolExecutor

    from orchestrail_v2.diagnostics import private_requests

    logger = logging.getLogger("httpx")
    with ThreadPoolExecutor(max_workers=1) as pool, private_requests():
        with private_requests():
            logger.info("nested %s", FAKES["COOKIE"])
        logger.info("outer %s", PERSON)
        pool.submit(logger.info, "unrelated transport").result()
    logger.info("public transport")
    isolated()
    assert "unrelated transport" in caplog.text and "public transport" in caplog.text


@pytest.mark.parametrize("backend", ["lab", "ai"])
def test_failed_child_hides_streams_and_arguments(
    isolated, monkeypatch, tmp_path, backend
):
    from orchestrail_v2.api import lab

    def stop(*args, **kwargs):
        raise subprocess.CalledProcessError(
            7, [FAKES["PASSWORD"]], output=FAKES["COOKIE"], stderr=repr(FAKES)
        )

    monkeypatch.setattr(subprocess, "check_output", stop)
    monkeypatch.setattr(subprocess, "Popen", stop)
    monkeypatch.setattr(live, "command", lambda: ["synthetic"])
    with pytest.raises(subprocess.CalledProcessError) as caught:
        if backend == "lab":
            lab.git(tmp_path, "status")
        else:
            live.cli(None, 1, lambda: True)
    isolated(failure(caught.value))
    assert caught.value.returncode == 7 and caught.value.__context__ is None


def test_auth_error_does_not_echo_cookie_as_operation_id(isolated):
    value = FAKES["COOKIE"][:50] + FAKES["COOKIE"][-4:]
    with TestClient(sandbox()) as client:
        response = client.get(
            "/v2/admin/infra-readiness",
            headers={
                "Cookie": f"orchestrail_session={value}",
                "Idempotency-Key": value,
            },
        )
    isolated(response.text)
    assert response.status_code == 401
    assert response.json()["error"]["operation_id"]


def test_ai_scrubs_config_and_keeps_identifiers(isolated):
    from orchestrail_v2.ai.redaction import clean

    result = clean(
        {
            "ref": "order-api",
            "config": os.environ["ORCHESTRAIL_GITLAB_USERS"],
            "key": FAKES[KEYS[8]],
        }
    )
    isolated(repr(result))
    assert result == {"ref": "order-api", "config": "[REDACTED]", "key": "[REDACTED]"}
