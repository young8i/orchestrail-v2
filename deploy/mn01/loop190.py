"""Independent registrations. No discovery of local users or automatic enrolment."""

import logging
import os
from pathlib import Path
import re
import resource
import sys
from fastapi import FastAPI, Response
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[2]
PROFILES = {
    "review": (19448, 19446, "ot190-review", "INDEPENDENT_SECURITY"),
    "owner": (19449, 19447, "ot190-owner", "DEVELOPER"),
}


def settings(profile):
    port, app, client, role = PROFILES[profile]
    return (
        f"https://127.0.0.1:{port}",
        client,
        f"https://127.0.0.1:{app}/v2/auth/oidc/callback",
        role,
    )


def locked():
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def deny(request, call_next):
        return Response(status_code=403, headers={"Cache-Control": "no-store"})

    return app


class Pinned:
    def __init__(self, value):
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), value)
        if len(value) != 65 or value[0] != 4:
            raise ValueError("canonical P-256 point required")
        self.value = value

    def read_bytes(self):
        return self.value


def configured(profile):
    if os.getenv("OT190_ISSUER_ENABLE") != "approved":
        return locked()
    from issuer import create

    issuer, client, callback, role = settings(profile)
    env = os.environ
    subject = env["OT190_SUBJECT"]
    org = env["OT190_ORG"]
    uid = int(env["OT190_CONSOLE_UID"])
    secret = env["OT190_CLIENT_SECRET"]
    if (
        not re.fullmatch(client + "-[a-f0-9]{32}", subject)
        or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", org)
        or uid < 501
        or (profile == "review" and uid == int(env["OT190_OWNER_UID"]))
        or not re.fullmatch("[A-Za-z0-9_-]{43,128}", secret)
    ):
        raise ValueError("registration incomplete")
    # Public point pinned by the authority at supervised enrolment, never browser-supplied.
    device = Pinned(bytes.fromhex(env["OT190_DEVICE_PUBLIC"]))
    if profile == "review" and (
        int(env["OT190_OWNER_UID"]) < 501
        or device.value == Pinned(bytes.fromhex(env["OT190_OWNER_PUBLIC"])).value
    ):
        raise ValueError("independent device required")
    return create(
        secret, device, registration=(issuer, client, callback, subject, org, role)
    )


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    action, profile = sys.argv[1:]
    port = PROFILES[profile][0]
    private = ROOT / ("issuer-" + profile + "-private")
    if action == "init":
        import provision

        private.mkdir(mode=0o700)
        provision.PRIVATE = private
        provision.certificates("190 loopback " + profile)
    elif action == "serve":
        import uvicorn

        uvicorn.run(
            configured(profile),
            host="127.0.0.1",
            port=port,
            proxy_headers=False,
            ssl_certfile=str(private / "tls.pem"),
            ssl_keyfile=str(private / "tls.key"),
            access_log=False,
            log_config=None,
        )
    else:
        raise SystemExit(1)



if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("startup failed") from None
