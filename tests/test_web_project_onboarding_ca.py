"""Managed CA bytes through the real admin API, PostgreSQL, local Vault and TLS client."""

import json
import os
import socket
import ssl
import subprocess
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Thread
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import select

from orchestrail_v2.api.app import create_app
from orchestrail_v2.infra.gitlab_transition import load_projects
from orchestrail_v2.infra.vault import generation
from orchestrail_v2.persistence import models as m
from orchestrail_v2.workspace import registry
from test_secret_redaction_onboarding import dump, scan
from test_web_project_onboarding import (
    BASE, PATH, PERSON, PROJECT, Upstream, get, lifecycle, project, rotation, send,
)
from test_web_project_onboarding_vault import pg_fixture

HOST = "git.ca-test.invalid"
ADDRESS = "10.87.23.29"
PEM = serialization.Encoding.PEM


def certificate(name, key, issuer=None):
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = datetime.now(UTC)
    builder = (
        x509.CertificateBuilder().serial_number(x509.random_serial_number())
        .subject_name(subject).issuer_name(issuer.subject if issuer else subject)
        .public_key(key.public_key()).not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=issuer is None, path_length=None), True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
    )
    if issuer:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False)
        builder = builder.add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
            issuer.public_key()), False)
    else:
        builder = builder.add_extension(x509.KeyUsage(
            digital_signature=False, content_commitment=False, key_encipherment=False,
            data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
            encipher_only=False, decipher_only=False), True)
    return builder


def authority(name):
    key = ec.generate_private_key(ec.SECP256R1())
    cert = certificate(name, key).sign(key, hashes.SHA256())
    return cert, key


def chain(directory, authority, host=HOST):
    ca, signer = authority
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = certificate(host, key, ca).sign(signer, hashes.SHA256())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with NamedTemporaryFile(dir=directory) as file:
        file.write(leaf.public_bytes(PEM))
        file.write(key.private_bytes(PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()))
        file.flush()
        context.load_cert_chain(file.name)
    return context


@pytest.fixture
def local(request, tmp_path, monkeypatch):
    _, env = pg_fixture(request)
    for name in list(os.environ):
        if name.startswith("ORCHESTRAIL_") or name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)
    root = tmp_path.resolve() / "private/infra/projects"
    monkeypatch.setenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR", str(root))
    monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
    first, second = authority("First"), authority("Second")
    upstream = Upstream()
    site = SimpleNamespace(root=root, directory=root / PROJECT, url=env["ORCHESTRAIL_DATABASE_URL"],
                           first=first[0].public_bytes(PEM), second=second[0].public_bytes(PEM),
                           upstream=upstream, methods=[], names=[], chain=chain(tmp_path, first),
                           replacement=chain(tmp_path, second), mismatch=chain(tmp_path, second, "wrong.invalid"))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def parse_request(self):
            ok = super().parse_request()
            if ok:
                site.methods.append(self.command)
            return ok

        def do_GET(self):
            path = urlsplit(self.path).path.removeprefix("/api/v4/")
            if path.endswith("/protected_branches"):
                path += "?per_page=100"
            item = upstream.routes.get((self.headers.get("Private-Token"), path))
            body = item if isinstance(item, bytes) else json.dumps(item).encode()
            self.send_response(200 if item is not None else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def select_chain(connection, hostname, context):
        site.names.append(hostname)
        connection.context = site.chain

    # Only the fixture's DNS answer and TCP route are local. The application
    # validates the address and pins it, then authenticates HOST over real TLS.
    resolve, connect = socket.getaddrinfo, socket.create_connection
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        port = server.server_port
        site.origin = f"https://{HOST}:{port}"

        def dns(host, *args, **kwargs):
            assert host in (HOST, "127.0.0.1")
            return resolve(ADDRESS if host == HOST else host, *args, **kwargs)

        def loopback(address, *args, **kwargs):
            assert address == (ADDRESS, port)
            return connect(server.server_address, *args, **kwargs)

        monkeypatch.setattr(socket, "getaddrinfo", dns)
        monkeypatch.setattr(socket, "create_connection", loopback)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.sni_callback = select_chain
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield site
        finally:
            server.shutdown()
            thread.join()
        assert set(site.methods) <= {"GET"} and set(site.names) <= {HOST}


@contextmanager
def application(site):
    app = create_app(site.url, env="test", allow_sandbox_auth=True)
    factory = app.state.session_factory
    try:
        with factory.begin() as db:
            if not db.get(m.UserRow, PERSON):
                db.add(m.UserRow(id=PERSON, name="合成", dept="QA", email="test@example.invalid",
                                 oidc_issuer="https://issuer.invalid", oidc_subject=PERSON, org_id="org-1"))
        with TestClient(app) as client:
            yield SimpleNamespace(client=client, factory=factory)
    finally:
        app.state.pilot.close()
        app.state.engine.dispose()


def check_ca(site, expected, step):
    path = site.directory / "ca.pem"
    config = load_projects(site.root)[PROJECT]
    if expected is None:
        assert "ca_bundle" not in config and not os.path.lexists(path)
        return
    assert Path(config["ca_bundle"]) == path and path.stat().st_mode & 0o777 == 0o600
    actual = path.read_bytes()
    if actual != expected:
        pytest.fail(f"{step} changed CA bytes, delta {len(actual) - len(expected)}, "
                    f"trimmed match {actual == expected.strip()}", pytrace=False)


def register(web, site, pem):
    data = project(2)
    integration = project(1, start=3)["repos"][0]
    integration["repo_role"] = "INTEGRATION_ONLY"
    data["repos"].append(integration)
    data.update(origin=site.origin, transport_policy=registry.HTTPS, confirm_intranet_http_risk=False)
    if pem is None:
        del data["ca_bundle_pem"]
    else:
        data["ca_bundle_pem"] = pem.decode()
    site.upstream.add(data)
    result = send(web, BASE, data, 201)
    assert result["config_version"] == 1 and result["ca_bundle_configured"] is (pem is not None)
    check_ca(site, pem, "POST")
    return data


def verify(web, site, expected, version):
    count = len(site.methods)
    attempts = len(site.names)
    report = send(web, PATH + "/verify", {})
    assert report["overall_status"] == expected and report["config_version"] == version
    assert report["remote_writes"] == 0 and len(report["repositories"]) == 3
    assert report["can_enable_simulation"] is (expected == "PASS")
    assert len(site.names) > attempts
    assert (len(site.methods) > count) is (expected == "PASS")
    return report


def edit(web, version, **fields):
    return send(web, PATH, dict(expected_config_version=version, change_reason="本机验证", **fields),
                method="PATCH")


def withdraw(web, site, version):
    result = send(web, PATH + "/lifecycle", lifecycle("WITHDRAW", version, confirm_project_id=PROJECT))
    assert result["onboarding_status"] == "REVOKED" and not result["ca_bundle_configured"]
    assert not site.directory.exists() and not load_projects(site.root)
    assert not list(site.root.parent.rglob("ca.pem"))
    with web.factory() as db:
        audit = db.scalars(select(m.AuditRow).filter_by(project_id=PROJECT)).all()
        assert audit and all(row.record["real_remote_writes"] == 0 for row in audit)
        assert not db.scalar(select(m.ProjectRoleRow).filter_by(project_id=PROJECT))


@pytest.mark.parametrize("form", ["lf", "openssl-lf", "no-lf", "crlf", "bundle", "mixed", "absent"])
def test_rename_preserves_installed_material(local, form, caplog):
    site = local
    pem = site.first
    assert pem.endswith(b"\n")
    if form == "openssl-lf":
        der = x509.load_pem_x509_certificate(pem).public_bytes(serialization.Encoding.DER)
        pem = subprocess.run(["openssl", "x509", "-inform", "DER", "-outform", "PEM"],
                             input=der, capture_output=True, check=True,
                             env={"PATH": os.environ["PATH"], "OPENSSL_CONF": os.devnull}).stdout
        assert pem.endswith(b"\n")
    elif form == "no-lf":
        pem = pem.removesuffix(b"\n")
    elif form == "crlf":
        pem = pem.replace(b"\n", b"\r\n")
    elif form == "bundle":
        pem = site.second + pem
    elif form == "mixed":
        pem = b"\n" + site.second + b"\n" + pem.replace(b"\n", b"\r\n") + b"\n"
    elif form == "absent":
        pem = None
    expected = "PASS" if pem else "FAIL"
    with application(site) as web:
        data = register(web, site, pem)
        report = verify(web, site, expected, 1)
        check_ca(site, pem, "verify")
        before = get(web, PATH)
        settings = json.loads((site.directory / "project.json").read_bytes())
        renamed = edit(web, 1, name="改名")
        assert renamed["config_version"] == 2 and renamed["last_verify_status"] == expected
    with application(site) as fresh:
        after = get(fresh, PATH)
        assert after == dict(before, name="改名", config_version=2, updated_at=renamed["updated_at"])
        assert after["last_step1_report"] == report
        assert json.loads((site.directory / "project.json").read_bytes()) == dict(settings, name="改名")
        assert generation(site.root) == 2
        with fresh.factory() as db:
            meta = db.get(m.ProjectRow, PROJECT).onboarding
            assert meta["last_verify_config_version"] == 2 and meta["last_step1_report"] == report
            assert db.get(m.ProjectRoleRow, (PERSON, PROJECT, "DEVELOPER"))
            markers = []
            for repo in data["repos"]:
                for role in ("delivery", "observer"):
                    token = repo[role + "_token"]
                    markers.append(token)
                    if (site.directory / (role + "." + repo["repo_key"])).read_bytes() != token.encode():
                        pytest.fail("managed credential changed", pytrace=False)
            scan(markers + ["-----BEGIN CERTIFICATE-----"], dump(db), caplog.text, after, renamed)
        check_ca(site, pem, "rename")
        if pem:
            assert after["onboarding_status"] == "VERIFIED"
            enabled = send(fresh, PATH + "/lifecycle", lifecycle("ENABLE_SIMULATION", 2))
            assert enabled["onboarding_status"] == "ACTIVE_SIMULATION"
            assert enabled["last_step1_report"] == report and not enabled["real_delivery_allowed"]
            check_ca(site, pem, "enable")
            verify(fresh, site, "PASS", 3)
        else:
            send(fresh, PATH + "/lifecycle", lifecycle("ENABLE_SIMULATION", 2), 422,
                 "PROJECT_VERIFY_REQUIRED")
        withdraw(fresh, site, 3 if pem else 2)


@pytest.mark.parametrize("action", ["lifecycle", "rotation", "policy"])
def test_other_commits_without_ca(local, action):
    site = local
    with application(site) as web:
        register(web, site, site.first)
        verify(web, site, "PASS", 1)
        if action == "lifecycle":
            send(web, PATH + "/lifecycle", lifecycle("ENABLE_SIMULATION", 1))
            check_ca(site, site.first, "enable")
            send(web, PATH + "/lifecycle", lifecycle("DISABLE", 2))
        elif action == "rotation":
            send(web, PATH + "/credentials/rotate", rotation())
        else:
            edit(web, 1, policy_version="p2")
        check_ca(site, site.first, action)
        withdraw(web, site, 3 if action == "lifecycle" else 2)


def check_rejection(site, reasons):
    # Independently distinguish a certificate error from an unreachable fixture.
    context = ssl.create_default_context(cafile=site.directory / "ca.pem")
    with socket.create_connection((ADDRESS, urlsplit(site.origin).port), timeout=3) as client:
        with pytest.raises(ssl.SSLCertVerificationError) as error:
            context.wrap_socket(client, server_hostname=HOST)
    assert error.value.verify_code in reasons


def test_private_file_policy_and_token_normalization(local):
    site = local
    with application(site) as web:
        repo = register(web, site, site.first)["repos"][0]
        key = repo["repo_key"]
        token = site.directory / ("delivery." + key)
        with token.open("ab") as stream:
            stream.write(b"\r\n")
        if load_projects(site.root)[PROJECT]["credentials"][key]["delivery"] != repo["delivery_token"]:
            pytest.fail("credential parsing changed", pytrace=False)
        path = site.directory / "ca.pem"
        change = dict(name="改名", expected_config_version=1)
        path.chmod(0o400)
        send(web, PATH, change, 503, "CREDENTIAL_VAULT_UNAVAILABLE", method="PATCH")
        path.chmod(0o600)
        path.write_bytes(site.first.ljust(32769, b"\n"))
        send(web, PATH, change, 422, method="PATCH")
        assert generation(site.root) == 1
        path.write_bytes(site.first)
        withdraw(web, site, 1)


def test_explicit_replacement_requires_reverification_with_correct_chain_and_host(local):
    site = local
    with application(site) as web:
        register(web, site, site.first)
        verify(web, site, "PASS", 1)
        send(web, PATH, dict(expected_config_version=1, ca_bundle_pem="invalid"), 422,
             "INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED", method="PATCH")
        check_ca(site, site.first, "invalid replacement")
        assert generation(site.root) == 1 and get(web, PATH)["last_verify_status"] == "PASS"
        new = site.second.replace(b"\n", b"\r\n")
        result = edit(web, 1, ca_bundle_pem=new.decode())
        assert result["last_verify_status"] == "UNVERIFIED" and not result["last_step1_report"]
        check_ca(site, new, "replace")
        send(web, PATH + "/lifecycle", lifecycle("ENABLE_SIMULATION", 2), 422, "PROJECT_VERIFY_REQUIRED")
        verify(web, site, "FAIL", 2)
        check_rejection(site, {20, 21})  # unknown issuer
        site.chain = site.mismatch
        verify(web, site, "FAIL", 2)
        check_rejection(site, {62})  # hostname mismatch
        site.chain = site.replacement
        verify(web, site, "PASS", 2)
        check_ca(site, new, "reverify")
        cleared = edit(web, 2, ca_bundle_pem=None)
        assert not cleared["ca_bundle_configured"] and cleared["last_verify_status"] == "UNVERIFIED"
        check_ca(site, None, "clear")
        verify(web, site, "FAIL", 3)
        withdraw(web, site, 3)
