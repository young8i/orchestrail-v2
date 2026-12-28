import os
import json
import ssl
from urllib.parse import urlsplit

ROLES = {
    "DEVELOPER",
    "PROJECT_MANAGER",
    "PROJECT_POLICY_ADMIN",
    "OPS",
    "INDEPENDENT_SECURITY",
    "AUDITOR",
    "PLATFORM_ADMIN",
}


def secure(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname
        and not (
            parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.query
            or "@" in parsed.netloc
        )
    )


def transport():
    ca = os.getenv("ORCHESTRAIL_OIDC_CA_BUNDLE")
    return dict(
        trust_env=False, verify=ssl.create_default_context(cafile=ca) if ca else True
    )


def settings():
    issuer = os.environ["ORCHESTRAIL_OIDC_ISSUER"]
    callback = os.environ["ORCHESTRAIL_OIDC_CALLBACK_URL"]
    allowed = os.getenv("ORCHESTRAIL_OIDC_CALLBACK_ALLOWLIST", callback).split(",")
    if not (
        secure(issuer)
        and secure(callback)
        and callback in allowed
        and urlsplit(callback).path == "/v2/auth/oidc/callback"
        and len(os.environ["ORCHESTRAIL_OIDC_STATE_SECRET"]) >= 32
    ):
        raise ValueError("invalid OIDC configuration")
    return issuer.rstrip("/") + "/.well-known/openid-configuration"


def validate(metadata):
    issuer = os.environ["ORCHESTRAIL_OIDC_ISSUER"]
    if issuer in ("https://127.0.0.1:19448", "https://127.0.0.1:19449"):
        if (
            any(
                metadata[k] != issuer + path
                for k, path in (
                    ("authorization_endpoint", "/authorize"),
                    ("token_endpoint", "/token"),
                    ("jwks_uri", "/keys"),
                )
            )
            or metadata.get("id_token_signing_alg_values_supported") != ["RS256"]
            or metadata.get("code_challenge_methods_supported") != ["S256"]
        ):
            raise ValueError("incorrect loopback discovery")
    if metadata["issuer"] != os.environ["ORCHESTRAIL_OIDC_ISSUER"] or not all(
        secure(metadata[k])
        for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")
    ):
        raise ValueError("invalid issuer metadata")
    return True


def permits(claims, org, assigned):
    raw = claims.get(os.getenv("ORCHESTRAIL_OIDC_ROLE_CLAIM", "roles"))
    if not isinstance(raw, list) or not all(isinstance(k, str) for k in raw):
        return False
    mapping = json.loads(os.getenv("ORCHESTRAIL_OIDC_ROLE_MAP", "{}"))
    mapped = {mapping.get(k, k if not mapping else None) for k in raw}
    return (
        bool(assigned)
        and claims.get("org_id") == org
        and set(assigned) <= mapped & ROLES
    )


def destination(raw):
    """Only the SPA root and the exact reviewable navigation vocabulary."""
    import re
    from urllib.parse import parse_qsl, urlencode

    if raw == "/":
        return raw
    if not re.fullmatch(r"/\?[A-Za-z0-9._=&-]{1,120}", raw):
        raise ValueError()
    pairs = parse_qsl(
        raw[2:], keep_blank_values=True, strict_parsing=True, max_num_fields=2
    )
    params = dict(pairs)
    if len(pairs) != len(params) or params.keys() - {"view", "task"}:
        raise ValueError()
    if "task" in params and not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", params["task"]):
        raise ValueError()
    if "view" in params and params["view"] not in {
        "workbench",
        "create",
        "task",
        "delivery",
        "project",
        "admin",
    }:
        raise ValueError()
    return "/?" + urlencode(params)


def loopback190(profile, root):
    """Require the registered point of trust before installing either local client."""
    from pathlib import Path

    port, app, client = {
        "review": (19448, 19446, "ot190-review"),
        "owner": (19449, 19447, "ot190-owner"),
    }[profile]
    issuer = f"https://127.0.0.1:{port}"
    callback = f"https://127.0.0.1:{app}/v2/auth/oidc/callback"
    env = os.environ
    if (
        env["ORCHESTRAIL_OIDC_ISSUER"] != issuer
        or env["ORCHESTRAIL_OIDC_CLIENT_ID"] != client
        or env["ORCHESTRAIL_OIDC_CALLBACK_URL"] != callback
        or env.get("ORCHESTRAIL_OIDC_CALLBACK_ALLOWLIST", callback) != callback
        or env.get("ORCHESTRAIL_OIDC_ROLE_MAP")
        or env.get("ORCHESTRAIL_OIDC_ROLE_CLAIM", "roles") != "roles"
        or len(env["ORCHESTRAIL_OIDC_CLIENT_SECRET"]) < 43
        or env["ORCHESTRAIL_OIDC_CLIENT_SECRET"] == env["ORCHESTRAIL_OIDC_STATE_SECRET"]
        or Path(env["ORCHESTRAIL_OIDC_CA_BUNDLE"]).resolve()
        != root / ("issuer-" + profile + "-private") / "ca.pem"
    ):
        raise ValueError("incorrect client registration")
    settings()
    transport()
