"""One-time, local-only pilot registration. Never imported by the API or worker."""

import datetime as dt
import ipaddress
import json
import os
from pathlib import Path
import secrets
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import psycopg
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from issuer import ISSUER, SUBJECT

PILOT = Path(__file__).resolve().parents[3] / "pilot-9e8760afe0c2"
OWNER = PILOT / "owner-188"
PRIVATE = OWNER / "private"


def save(name, value):
    with (PRIVATE / name).open("xb") as stream:
        stream.write(value)


def certificates(label="mn01 isolated pilot 188"):
    now = dt.datetime.now(dt.UTC)
    ca, leaf = (rsa.generate_private_key(public_exponent=65537, key_size=3072) for _ in range(2))
    authority = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
    pem = serialization.Encoding.PEM
    for key, root in ((ca, True), (leaf, False)):
        subject = (
            authority if root else x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
        )
        builder = (
            x509.CertificateBuilder()
            .issuer_name(authority)
            .subject_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=2))
            .not_valid_after(now + dt.timedelta(days=7))
            .add_extension(x509.BasicConstraints(ca=root, path_length=0 if root else None), True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()), False
            )
            .add_extension(
                x509.KeyUsage(True, False, not root, False, False, root, root, False, False), True
            )
        )
        if not root:
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                False,
            )
            builder = builder.add_extension(
                x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), False
            )
        cert = builder.sign(ca, hashes.SHA256())
        save("ca.pem" if root else "tls.pem", cert.public_bytes(pem))
        if root:
            save("ca.der", cert.public_bytes(serialization.Encoding.DER))
    save(
        "tls.key",
        leaf.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
    )


def grants(db, name, role):
    # Only the pilot's new runtime roles. No DDL, membership or ownership grants.
    password = secrets.token_urlsafe(36)
    verifier = db.pgconn.encrypt_password(
        password.encode(), name.encode(), b"scram-sha-256"
    ).decode()
    db.execute(
        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} CONNECTION LIMIT 12").format(
            sql.Identifier(name), sql.Literal(verifier)
        )
    )
    save(role, password.encode())

    def grant(rights, tables):
        db.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(
                sql.SQL(rights), sql.SQL(tables), sql.Identifier(name)
            )
        )

    grant(
        "SELECT",
        "projects,users,project_roles,user_access,policy_packs,emergency_halts,budget_overrides,repo_write_grants",
    )
    # PostgreSQL requires UPDATE on one column for FOR SHARE.
    grant("UPDATE(user_id)", "project_roles,user_access")
    grant("UPDATE(policy_version)", "projects")
    grant("UPDATE(granted_at)", "repo_write_grants")
    grant("UPDATE(consumed_at)", "budget_overrides")
    grant(
        "SELECT,INSERT,UPDATE",
        "tasks,task_revisions,task_runs,decisions,artifacts,executions,outbox_commands,ai_usage_ledger,test_service_leases,fix_round_ledger,pilot_records",
    )
    grant("SELECT,INSERT", "task_timeline_events,plan_versions")
    grant("INSERT", "control_audit")
    delivery = "deliveries,delivery_repositories,delivery_attempts,delivery_observations"
    if role == "api":
        grant("SELECT,INSERT,UPDATE", delivery + ",sessions,idempotency_operations")
        grant("INSERT", "policy_packs,user_access,repo_write_grants")
        grant("SELECT", "execution_nodes")
    else:
        grant("SELECT", delivery)
        grant("UPDATE(context)", "deliveries")
        grant("SELECT,INSERT,UPDATE", "execution_nodes")


def setup(heads):
    from orchestrail_v2.persistence import models as m
    from orchestrail_v2.api.governance import checks

    if set(heads) != {"order-api", "shop-web"}:
        raise ValueError()
    PRIVATE.mkdir(mode=0o700)
    certificates()
    for name in ("client", "state"):
        save(name, secrets.token_urlsafe(48).encode())
    engine = create_engine(
        "postgresql+psycopg://",
        creator=lambda: psycopg.connect(
            dbname="orchestrail",
            host="127.0.0.1",
            port=15432,
            user="postgres",
            password=(PILOT / "inject/pg/password").read_text().strip(),
            connect_timeout=4,
        ),
    )
    with engine.begin() as connection:
        db = connection.connection.driver_connection
        if db.execute(
            "SELECT EXISTS(SELECT 1 FROM users) OR EXISTS(SELECT 1 FROM projects) OR EXISTS(SELECT 1 FROM tasks)"
        ).fetchone()[0]:
            raise RuntimeError("nonempty pilot")
        for role in ("api", "worker"):
            grants(db, "ot188_" + role, role)
        with Session(connection) as session:
            repos = [
                dict(
                    repo_key=k,
                    baseline=v,
                    status="READY",
                    node="runner-sh-02",
                    target_branch="main",
                )
                for k, v in sorted(heads.items())
            ]
            repos.append(
                dict(
                    repo_key="mall-gateway",
                    status="INTEGRATION_ONLY",
                    node="runner-sh-02",
                    target_branch="main",
                )
            )
            project = m.ProjectRow(
                id="mall-core",
                org_id="org-mn01",
                name="mn01 合成商城",
                policy_version="mn01-188",
                repos_json=json.dumps(repos),
                checks_json="[]",
                admission={
                    scope: {"wang": sorted(heads)} for scope in ("write", "deliver", "accept")
                },
            )
            project.checks_json = json.dumps(checks(project))
            user = m.UserRow(
                id="wang",
                org_id=project.org_id,
                name="试点负责人 wang",
                dept="试点",
                email="wang@pilot.invalid",
                oidc_issuer=ISSUER,
                oidc_subject=SUBJECT,
            )
            session.add_all([project, user])
            session.flush()
            session.add(m.ProjectRoleRow(project_id=project.id, user_id=user.id, role="DEVELOPER"))
            session.flush()
    engine.dispose()


if __name__ == "__main__":
    import re
    import traceback

    os.umask(0o077)
    try:
        if not all(re.fullmatch("[0-9a-f]{40}", value) for value in sys.argv[1:]):
            raise ValueError()
        setup(dict(zip(("order-api", "shop-web"), sys.argv[1:], strict=True)))
        print("pilot roles and subject provisioned")
    except Exception as exc:
        print(
            type(exc).__name__,
            getattr(exc, "sqlstate", None),
            [t.lineno for t in traceback.extract_tb(exc.__traceback__) if t.filename == __file__],
        )
        raise SystemExit(1)
