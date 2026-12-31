"""Single-client loopback issuer. Optional enrolled devices bind a subject to each proof."""

import base64
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import parse_qsl, urlencode

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from joserfc import jwt
from joserfc.jwk import RSAKey

ISSUER = "https://127.0.0.1:19445"
APP = "https://127.0.0.1:19444"
CALLBACK = APP + "/v2/auth/oidc/callback"
CLIENT = "mn01-control"
SUBJECT = "mn01-pilot-wang"


def check(value):
    if not value:
        raise HTTPException(400, "invalid_request")


def create(client_secret, device_key, *, registration=None, device=None):
    issuer, client, callback, subject, org, role = registration or (
        ISSUER,
        CLIENT,
        CALLBACK,
        SUBJECT,
        "org-mn01",
        "DEVELOPER",
    )
    label = "独立安全员" if role == "INDEPENDENT_SECURITY" else "wang（开发者）"
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    signing = RSAKey.generate_key(
        2048, parameters={"kid": secrets.token_hex(16), "use": "sig"}
    )
    waiting, codes = {}, {}

    def store(entries, value, ttl):
        now = time.monotonic()
        for key in list(entries):
            if entries[key][0] <= now:
                del entries[key]
        check(len(entries) < 32)
        key = secrets.token_urlsafe(32)
        entries[key] = (now + ttl, value)
        return key

    def consume(entries, key):
        expiry, value = entries.pop(key, (0, None))
        check(expiry > time.monotonic())
        return value

    @app.middleware("http")
    async def protect(request, call_next):
        if (
            request.headers.getlist("host") != [issuer.removeprefix("https://")]
            or request.url.scheme != "https"
            or request.scope["raw_path"] != request.url.path.encode()
            or (request.url.query and request.url.path != "/authorize")
            or len(request.headers.getlist("authorization")) > 1
            or len(request.headers.getlist("x-mn01-presence")) > 1
        ):
            return HTMLResponse(
                "", status_code=400, headers={"Cache-Control": "no-store"}
            )
        result = await call_next(request)
        result.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return result

    @app.get("/.well-known/openid-configuration")
    async def discovery():
        return dict(
            issuer=issuer,
            authorization_endpoint=(device.origin + "/device" if device else issuer) + "/authorize",
            token_endpoint=issuer + "/token",
            jwks_uri=issuer + "/keys",
            response_types_supported=["code"],
            subject_types_supported=["public"],
            id_token_signing_alg_values_supported=["RS256"],
            scopes_supported=["openid"],
            grant_types_supported=["authorization_code"],
            code_challenge_methods_supported=["S256"],
            token_endpoint_auth_methods_supported=["client_secret_basic"],
            claims_supported=[
                "iss",
                "sub",
                "aud",
                "iat",
                "exp",
                "nonce",
                "org_id",
                "roles",
            ],
        )

    @app.get("/keys")
    async def keys():
        return {"keys": [signing.as_dict(private=False)]}

    @app.get("/authorize")
    async def authorize(request: Request):
        q = request.query_params
        expected = dict(
            client_id=client,
            redirect_uri=callback,
            scope="openid",
            response_type="code",
            code_challenge_method="S256",
        )
        check(len(q.multi_items()) == len(q))
        check(set(q) == set(expected) | {"state", "nonce", "code_challenge"})
        check(all(q[k] == v for k, v in expected.items()))
        check(
            all(
                re.fullmatch(r"[A-Za-z0-9._~-]{16,128}", q[k])
                for k in ("state", "nonce")
            )
        )
        check(re.fullmatch(r"[A-Za-z0-9_-]{43}", q["code_challenge"]))
        challenge = store(waiting, dict(q), 180)
        if device:
            return device.begin(challenge, request)
        return HTMLResponse(f"""<!doctype html><meta charset=utf-8><title>mn01 试点登记</title>
        <h2>本人登记与登录</h2><p>仅限本机 · mall-core · {label}</p>
        <p>请核对身份。继续将使用 macOS 本机身份验证，不会批准交付。</p>
        <a href="/presence/{challenge}">验证本人并登录</a><p>此请求 3 分钟有效。过期后请重新打开试点窗口。</p>""")

    def verify(challenge, supplied):
        check(re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge))
        try:
            signature = base64.b64decode(supplied, validate=True)
            principal = (subject, role)
            if device:
                principal = device.principal(challenge.encode(), signature, principal)
            else:
                public = ec.EllipticCurvePublicKey.from_encoded_point(
                    ec.SECP256R1(), device_key.read_bytes()
                )
                public.verify(signature, challenge.encode(), ec.ECDSA(hashes.SHA256()))
        except (ValueError, OSError, InvalidSignature):
            raise HTTPException(403, "owner_required") from None
        q = consume(waiting, challenge)
        code = store(codes, (q, principal), 60)
        return RedirectResponse(
            callback + "?" + urlencode(dict(code=code, state=q["state"])), 303
        )

    if device:
        device.install(app, verify)
    else:
        @app.post("/presence/{challenge}")
        async def presence(challenge: str, request: Request):
            return verify(challenge, request.headers.get("X-Mn01-Presence", ""))

    @app.post("/token")
    async def token(request: Request):
        auth = (
            "Basic " + base64.b64encode(f"{client}:{client_secret}".encode()).decode()
        )
        supplied = request.headers.get("authorization", "")
        if not supplied.isascii() or not hmac.compare_digest(supplied, auth):
            raise HTTPException(401, "invalid_client")
        check(
            request.headers.get("content-type", "").split(";")[0]
            == "application/x-www-form-urlencoded"
        )
        raw = await request.body()
        check(len(raw) < 4096 and raw.isascii())
        pairs = parse_qsl(raw.decode(), keep_blank_values=True)
        f = dict(pairs)
        check(
            len(pairs) == len(f)
            and set(f) == {"grant_type", "code", "code_verifier", "redirect_uri"}
        )
        check(f["grant_type"] == "authorization_code" and f["redirect_uri"] == callback)
        check(re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", f["code_verifier"]))
        q, principal = consume(codes, f["code"])
        user_subject, user_role, *tenant = principal
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(f["code_verifier"].encode()).digest()
        )
        check(hmac.compare_digest(challenge.rstrip(b"=").decode(), q["code_challenge"]))
        now = int(time.time())
        claims = dict(
            iss=issuer,
            aud=client,
            sub=user_subject,
            nonce=q["nonce"],
            iat=now,
            exp=now + 120,
            org_id=tenant[0] if tenant else org,
            roles=[user_role],
        )
        signed = jwt.encode({"alg": "RS256", "kid": signing.kid}, claims, signing)
        return dict(
            id_token=signed,
            token_type="Bearer",
            access_token=secrets.token_urlsafe(32),
            expires_in=120,
            scope="openid",
        )

    return app
