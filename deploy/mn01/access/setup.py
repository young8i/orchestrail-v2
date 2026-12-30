"""One-time bootstrap in ~/Orchestrail196. No inherited service configuration."""

import datetime as dt
import ipaddress
import os
from pathlib import Path
import plistlib
import pwd
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import injection  # noqa: E402

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID


def tls(directory, name, ip):
    now = dt.datetime.now(dt.UTC)
    address = ipaddress.ip_address(ip)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())

    def builder(common, signer, public, days):
        return (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common)]))
            .issuer_name(signer)
            .public_key(public)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=days))
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                False,
            )
        )

    title = "Orchestrail 196 " + name
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, title)])
    local = name == "issuer"
    allowed = [x509.IPAddress(ipaddress.ip_network(ip + "/32"))]
    san = [x509.IPAddress(address)]
    if local:
        allowed.append(x509.DNSName("localhost"))
        san.append(x509.DNSName("localhost"))
    else:
        allowed.append(x509.DNSName("ot196.invalid"))
    ca = (
        builder(title, issuer, ca_key.public_key(), 31)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            True,
        )
        .add_extension(
            x509.NameConstraints(allowed, None), True
        )
        .sign(ca_key, hashes.SHA256())
    )
    cert = (
        builder("localhost" if local else "ot196.invalid", issuer, key.public_key(), 30)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, False, False, False, False),
            True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        .add_extension(x509.SubjectAlternativeName(san), False)
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    for suffix, data in [
        ("-ca.pem", ca.public_bytes(pem)),
        (".pem", cert.public_bytes(pem)),
        (
            ".key",
            key.private_bytes(
                pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            ),
        ),
    ]:
        with (directory / (name + suffix)).open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(data)


def checked_tls(root):
    """Validate local certificate pairs and the rotation window, without printing material."""
    from cryptography.x509.verification import PolicyBuilder, Store

    directory = injection.directory(root / "private")
    now = dt.datetime.now(dt.UTC)
    for name, ip in (("edge", "10.68.30.30"), ("issuer", "127.0.0.1")):
        bundle = injection.private_bytes(directory / (name + "-ca.pem"))
        chain = x509.load_pem_x509_certificates(
            injection.private_bytes(directory / (name + ".pem"))
        )
        key = serialization.load_pem_private_key(
            injection.private_bytes(directory / (name + ".key")), None
        )
        injection.require(chain[0].public_key() == key.public_key())
        verifier = (
            PolicyBuilder()
            .store(Store(x509.load_pem_x509_certificates(bundle)))
            .time(now)
            .build_server_verifier(x509.IPAddress(ipaddress.ip_address(ip)))
        )
        trusted = verifier.verify(chain[0], chain[1:])
        injection.require(
            all(cert.not_valid_after_utc > now + dt.timedelta(days=7) for cert in trusted)
        )
        if name == "issuer":
            injection.require(
                "localhost"
                in chain[0]
                .extensions.get_extension_for_class(x509.SubjectAlternativeName)
                .value.get_values_for_type(x509.DNSName)
            )


def write_private(path, data):
    import tempfile

    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
    os.replace(out.name, path)


def services(root):
    injection.initialize(root)
    path = root / "deploy/mn01/access"
    write_private(
        root / "edge.conf", (path / "edge.conf").read_text().replace("@ROOT@", str(root)).encode()
    )
    prefix = [
        "/usr/bin/env",
        "-i",
        "PATH=" + injection.PATH,
        f"HOME={root}",
        f"TMPDIR={root}/tmp",
        "LANG=en_US.UTF-8",
    ]
    for name in ("db", "issuer", "review", "api", "worker", "web"):
        if name == "db":
            args = [
                f"DYLD_LIBRARY_PATH={root}/pg/deps",
                str(root / "pg/Cellar/postgresql@16/16.16/bin/postgres16"),
                "-D",
                str(root / "data"),
                "-k",
                str(root / "run"),
                "-p",
                "28446",
                "-h",
                "",
                "-c",
                "unix_socket_permissions=0700",
                "-c",
                "shared_buffers=32MB",
                "-c",
                "max_connections=32",
                "-c",
                "log_min_error_statement=panic",
                "-c",
                "log_statement=none",
                "-c",
                "log_min_messages=panic",
            ]
        elif name == "web":
            args = [
                "/opt/homebrew/bin/nginx",
                "-p",
                str(root) + "/",
                "-c",
                "edge.conf",
                "-e",
                "/dev/null",
            ]
        else:
            args = [str(root / "bin/python3.12"), "-IB", str(path / "service.py"), name]
        config = dict(
            Label=f"local.orchestrail.196.{name}",
            RunAtLoad=True,
            KeepAlive=True,
            ThrottleInterval=10,
            ProcessType="Background",
            WorkingDirectory=str(root),
            Umask=0o077,
            ProgramArguments=prefix + args,
            SoftResourceLimits={"Core": 0},
        )
        write_private(root / f"{name}.plist", plistlib.dumps(config))


def main():
    os.umask(0o077)
    root = Path.cwd()
    account = pwd.getpwuid(os.getuid())
    if root != Path(account.pw_dir) / "Orchestrail196" or root.stat().st_mode & 0o077:
        raise SystemExit(1)
    if sys.argv[1:] == ["tls-check"]:
        try:
            checked_tls(root)
        except Exception:
            raise SystemExit("TLS rotation required") from None
        print("TLS valid beyond 7 days")
        raise SystemExit(0)
    if sys.argv[1:] == ["init"]:
        injection.initialize(root)
        directory = root / "private"
        tls(directory, "edge", "10.68.30.30")
        tls(directory, "issuer", "127.0.0.1")
        for name in ("client", "state"):
            with (directory / name).open("x") as out:
                out.write(secrets.token_urlsafe(48))
        (root / "data/pg_ident.conf").write_text(
            "".join(
                f"local196 {account.pw_name} ot196_{r}\n"
                for r in ("owner", "api", "worker", "review")
            )
        )
        (root / "data/pg_hba.conf").write_text(
            "local postgres ot196_owner peer map=local196\n"
            "local ot196 ot196_owner,ot196_api,ot196_worker,ot196_review peer map=local196\n"
        )
    services(root)



if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("startup failed") from None
