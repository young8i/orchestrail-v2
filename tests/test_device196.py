"""Synthetic local presence; never access the deployed identity."""

import base64
import hashlib
from pathlib import Path
import secrets
from urllib.parse import urlsplit, parse_qs
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient


def test_compare_and_confirm(tmp_path, monkeypatch):
    import runpy

    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "deploy/mn01/access"))
    service = runpy.run_path(
        str(Path(__file__).parents[1] / "deploy/mn01/access/service.py")
    )
    origin = "https://127.0.0.1:29876"
    issuer = "https://127.0.0.1:29877"
    app = service["issuer_app"](
        origin, issuer, tmp_path, secrets.token_urlsafe(), "synthetic"
    )
    key = ec.generate_private_key(ec.SECP256R1())
    (tmp_path / "device.pub").write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
    )
    args = dict(
        client_id=service["CLIENT"],
        redirect_uri=origin + service["CALLBACK"],
        scope="openid",
        response_type="code",
        code_challenge_method="S256",
        state=secrets.token_urlsafe(),
        nonce=secrets.token_urlsafe(),
        code_challenge=base64.urlsafe_b64encode(
            hashlib.sha256(secrets.token_bytes(32)).digest()
        )
        .rstrip(b"=")
        .decode(),
    )
    with TestClient(app, base_url=issuer, follow_redirects=False) as test:
        assert (
            test.get("/.well-known/openid-configuration").json()[
                "authorization_endpoint"
            ]
            == origin + "/device/authorize"
        )
        page = test.get("/authorize", params=args)
        assert page.status_code == 200
        challenge = (tmp_path / "request").read_bytes()
        assert (
            hashlib.sha256(challenge).hexdigest()[:12].upper() in page.text
            and challenge.decode() not in page.text
        )
        assert test.post("/presence/x").status_code == 404
        cookie = test.cookies.get("__Secure-ot196-presence")
        headers = {"origin": origin, "cookie": "__Secure-ot196-presence=" + cookie}
        assert test.post("/confirm", headers=headers).status_code == 409
        (tmp_path / "approval").write_bytes(
            key.sign(challenge, ec.ECDSA(hashes.SHA256()))
        )
        assert test.post("/confirm", headers={"origin": origin}).status_code == 403
        assert (
            test.post("/confirm", headers=headers | {"origin": issuer}).status_code
            == 403
        )
        response = test.post("/confirm", headers=headers)
        assert response.status_code == 303
        callback = urlsplit(response.headers["location"])
        assert callback.path == service["CALLBACK"] and parse_qs(callback.query)[
            "state"
        ] == [args["state"]]
        assert test.post("/confirm", headers=headers).status_code == 403
        assert not (tmp_path / "approval").exists()
