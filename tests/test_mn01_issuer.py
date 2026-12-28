"""Synthetic keys only. Never involve the device or the live user database."""

import base64
import hashlib
import runpy
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey

issuer = runpy.run_path(str(Path(__file__).parents[1] / "deploy/mn01/issuer.py"))


@pytest.mark.parametrize("wrong_verifier", [True, False])
def test_owner_presence_and_single_use_code(tmp_path, wrong_verifier):
    key = ec.generate_private_key(ec.SECP256R1())
    public = tmp_path / "test.pub"
    client_secret = secrets.token_urlsafe(32)
    target, client = issuer["ISSUER"], issuer["CLIENT"]
    verifier = secrets.token_urlsafe(40)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    args = dict(
        client_id=client,
        redirect_uri=issuer["CALLBACK"],
        response_type="code",
        scope="openid",
        state=secrets.token_urlsafe(),
        nonce=secrets.token_urlsafe(),
        code_challenge=challenge,
        code_challenge_method="S256",
    )
    with TestClient(
        issuer["create"](client_secret, public), base_url=target, follow_redirects=False
    ) as test:
        assert test.get("/.well-known/openid-configuration").json()["issuer"] == target
        for change in (
            {"redirect_uri": "https://invalid.invalid/"},
            {"scope": "profile"},
            {"code_challenge_method": "plain"},
            {"client_id": "unknown"},
        ):
            assert test.get("/authorize", params=args | change).status_code == 400
        page = test.get("/authorize", params=args)
        assert page.status_code == 200
        path = page.text.split('href="')[1].split('"')[0]
        assert test.post(path).status_code == 403
        public.write_bytes(
            key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
        )
        assert test.post(path).status_code == 403
        proof = key.sign(path.split("/")[-1].encode(), ec.ECDSA(hashes.SHA256()))
        headers = {"X-Mn01-Presence": base64.b64encode(proof).decode()}
        result = test.post(path, headers=headers)
        assert result.status_code == 303
        assert test.post(path, headers=headers).status_code == 400
        parameters = parse_qs(urlsplit(result.headers["location"]).query)
        assert parameters["state"] == [args["state"]]
        body = dict(
            grant_type="authorization_code",
            code=parameters["code"][0],
            redirect_uri=args["redirect_uri"],
            code_verifier=secrets.token_urlsafe(40) if wrong_verifier else verifier,
        )
        assert test.post("/token", data=body).status_code == 401
        result = test.post("/token", data=body, auth=(client, client_secret))
        assert test.post("/token", data=body, auth=(client, client_secret)).status_code == 400
        if wrong_verifier:
            assert result.status_code == 400
            return
        jwk = test.get("/keys").json()["keys"][0]
        assert "d" not in jwk
        claims = jwt.decode(
            result.json()["id_token"], RSAKey.import_key(jwk), algorithms=["RS256"]
        ).claims
        assert (claims["iss"], claims["aud"], claims["nonce"]) == (target, client, args["nonce"])
        assert claims["roles"] == ["DEVELOPER"] and claims["sub"] == issuer["SUBJECT"]
