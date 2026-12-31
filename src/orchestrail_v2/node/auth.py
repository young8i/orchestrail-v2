"""Per-node trust pins. No user session, forwarded address, DNS or ambient proxy."""

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import ssl
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import Request
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from ..ai.redaction import SENSITIVE, contains_credentials
from ..api.errors import fail
from ..diagnostics import PrivateDict, private_requests
from ..persistence import models as m
from ..workspace.platform import check_private


def private_json(path):
    p = Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():
        raise ValueError()
    with p.open() as src:
        st = os.fstat(src.fileno())
        check_private(p, descriptor=src.fileno())
        if st.st_size > 65536:
            raise ValueError()
        from ..ai.drivers.live import unique
        return json.load(src, object_pairs_hook=unique)


def endpoint(value):
    url = urlsplit(value)
    ip = ipaddress.ip_address(url.hostname)
    allowed = ip.is_loopback or any(
        ip in ipaddress.ip_network(block)
        for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
    )
    host = f"[{ip}]" if ip.version == 6 else str(ip)
    if not (
        allowed
        and not ip.is_link_local
        and not ip.is_unspecified
        and url.port
        and url.port >= 1024
        and "%" not in host
        and url.scheme in (["http", "https"] if ip.is_loopback else ["https"])
        and value == f"{url.scheme}://{host}:{url.port}"
    ):
        raise ValueError()
    return value


def trust(node):
    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", node) or (
        node == "CONTROL_ONLY" or SENSITIVE.search(node) or contains_credentials(node)
    ):
        raise ValueError()
    spec = private_json(os.environ["ORCHESTRAIL_NODE_TRUST_FILE"])[node]
    if not (
        isinstance(spec["key"], str)
        and len(spec["key"]) >= 32
        and 0 < len(spec["org_id"]) <= 64
    ):
        raise ValueError()
    if spec.get("endpoint"):
        endpoint(spec["endpoint"])
    return PrivateDict(spec)


def mac(key, node, path, stamp, nonce, data):
    message = f"POST\n{node}\n{path}\n{stamp}\n{nonce}\n".encode() + data
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


def signed(node, path, data):
    nonce, stamp = secrets.token_hex(16), str(int(time.time()))
    return {
        "Content-Type": "application/json",
        "X-Node-Id": node,
        "X-Node-Time": stamp,
        "X-Node-Nonce": nonce,
        "X-Node-Signature": mac(trust(node)["key"], node, path, stamp, nonce, data),
    }


@private_requests()
def call(node, base, path, payload):
    data = json.dumps(payload, separators=(",", ":")).encode()
    resp = httpx.post(
        endpoint(base) + path,
        content=data,
        headers=signed(node, path, data),
        trust_env=False,
        follow_redirects=False,
        timeout=25,
        verify=ssl.create_default_context(cafile=os.getenv("ORCHESTRAIL_NODE_CA_FILE"))
        if base.startswith("https:")
        else True,
    )
    if resp.status_code != 200 or len(resp.content) > 8_000_000:
        raise ValueError()
    return resp.json()


async def identity(request: Request):
    headers = request.headers
    try:
        if (
            request.url.query
            or request.scope["raw_path"] != request.url.path.encode()
            or any(
                k in headers
                for k in ("cookie", "authorization", "x-actor-id", "origin", "referer", "forwarded")
            )
            or any(
                k.startswith(("sec-", "x-forwarded-")) for k in headers
            )
            or any(
                len(headers.getlist(k)) != 1
                for k in (
                    "x-node-id",
                    "x-node-time",
                    "x-node-nonce",
                    "x-node-signature",
                )
            )
        ):
            raise ValueError()
        node = headers["x-node-id"]
        spec = trust(node)
        stamp, nonce = headers["x-node-time"], headers["x-node-nonce"]
        data = await request.body()
        if not (
            len(data) <= 180_000
            and abs(time.time() - int(stamp)) <= 30
            and re.fullmatch("[a-f0-9]{32}", nonce)
            and hmac.compare_digest(
                headers["x-node-signature"],
                mac(spec["key"], node, request.url.path, stamp, nonce, data),
            )
        ):
            raise ValueError()
        # A replay is rejected across API processes too, even after reconnect.
        with request.app.state.session_factory.begin() as db:
            db.execute(delete(m.NodeNonce).where(m.NodeNonce.expires_at < m.utcnow()))
            db.add(
                m.NodeNonce(
                    digest=hashlib.sha256(f"{node}:{nonce}".encode()).hexdigest(),
                    expires_at=m.utcnow() + timedelta(seconds=65),
                )
            )
    except (OSError, LookupError, TypeError, ValueError, IntegrityError):
        fail(403, "ROLE_FORBIDDEN")
    return node, spec
