"""Validated project registry. The existing JSON column stays the only repo list."""

import hashlib
import ipaddress
import json
import os
import socket
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..ai.redaction import contains_credentials
from ..api.errors import fail
from .platform import relative

TEMPLATE = "SANDBOX_TEMPLATE"
REAL = "REAL_GIT"
MANAGED = "MANAGED_PREVIEW"
HEADLESS = "HEADLESS_CHECKS_ONLY"
HTTP = "CONTROLLED_INTRANET_HTTP"
HTTPS = "HTTPS_STRICT"
type PreviewMode = Literal["MANAGED_PREVIEW", "HEADLESS_CHECKS_ONLY"]
type GitTransportPolicy = Literal["HTTPS_STRICT", "CONTROLLED_INTRANET_HTTP"]
type RepoTopology = Literal["SINGLE_REPO", "MULTI_REPO"]
type RepoRole = Literal["MODIFIABLE", "INTEGRATION_ONLY"]
type WorkspaceKind = Literal["REAL_GIT", "SANDBOX_TEMPLATE"]
IDENTIFIER = r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}"


def identifier(value):
    if not re.fullmatch(IDENTIFIER, value) or contains_credentials(value):
        raise ValueError("invalid identifier")
    relative(value)
    return value


def branch(value):
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 240
        or value.startswith(("-", "refs/"))
        or value in ("@", "HEAD")
        or re.search(r"\.\.|@\{|[\s\[\^~:?*\\\x00-\x1f\x7f]", value)
        or any(not p or p.startswith(".") or p.endswith(".lock") for p in value.split("/"))
        or value.endswith(".")
        or contains_credentials(value)
    ):
        fail(422, "REPO_TARGET_BRANCH_INVALID", reason="INVALID_REF")
    return value


RFC1918 = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8",
                                                  "172.16.0.0/12", "192.168.0.0/16"))


def intranet_origins():
    raw = os.getenv("ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST", "").strip()
    limits = [v.strip() for v in raw.split(",")] if raw else []
    if any(not origin_allowed(v, v) or not v.startswith("http://") or
           not any(ipaddress.ip_address(urlsplit(v).hostname) in net for net in RFC1918)
           for v in limits):
        raise ValueError("invalid origin configuration")
    return limits


def safe_address(value):
    address = ipaddress.ip_address(value)
    if (address.is_multicast or address.is_unspecified or address.is_link_local
            or address.is_loopback or address.is_reserved or "%" in value
            or getattr(address, "ipv4_mapped", None)
            or not (address.is_global or any(address in n for n in RFC1918))):
        raise ValueError("unsafe upstream")
    return str(address)


def resolve_host(origin):
    url = urlsplit(origin)
    addresses = socket.getaddrinfo(url.hostname, url.port or 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("missing upstream")
    # Reject the whole answer if it mixes usable and forbidden destinations.
    return tuple(dict.fromkeys(safe_address(item[4][0]) for item in addresses))


def web_origin(origin, policy, confirm=False, pem=None):
    if not origin_allowed(origin, origin):
        return False
    url = urlsplit(origin)
    if policy == HTTP and url.scheme == "http":
        try:
            limits = intranet_origins()
        except ValueError:
            return False
        return (confirm is True and pem is None
                and any(ipaddress.ip_address(url.hostname) in net for net in RFC1918)
                and (not limits or origin in limits))
    if policy != HTTPS or url.scheme != "https":
        return False
    try:
        ipaddress.ip_address(url.hostname)
    except ValueError:
        if (url.hostname.rstrip(".").endswith(".localhost")
                or url.hostname.rstrip(".") == "localhost"
                or re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", url.hostname)):
            return False
        return all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                   for label in url.hostname.split("."))
    try:
        return bool(safe_address(url.hostname))
    except ValueError:
        return False


def origin_allowed(origin, pin):
    try:
        url = urlsplit(origin)
        host = url.hostname
        if not host or not re.fullmatch(r"[a-z0-9.:-]+", host):
            return False
        authority = f"[{host}]" if ":" in host else host
        if origin != f"{url.scheme}://{authority}" + (f":{url.port}" if url.port else ""):
            return False
        if url.scheme == "https":
            return ":" not in host or bool(safe_address(host))
        ip = ipaddress.IPv4Address(host)
        return bool(
            url.scheme == "http"
            and origin == pin
            and url.port
            and (ip.is_loopback or any(ip in net for net in RFC1918))
        )
    except (ValueError, TypeError):
        return False


class Repository(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    repo_key: str
    display_name: str = Field(min_length=1, max_length=128)
    remote_origin: str | None = None
    project_path: str | None = None
    gitlab_project_id: int | None = Field(default=None, gt=0)
    default_target_branch: str
    repo_role: RepoRole
    node_selector: str
    workspace_kind: WorkspaceKind
    status: str
    baseline: str | None = None

    @model_validator(mode="after")
    def check(self):
        identifier(self.repo_key)
        identifier(self.node_selector)
        branch(self.default_target_branch)
        if contains_credentials(self.model_dump()) or re.search(r"[\x00-\x1f]", self.display_name):
            raise ValueError("unsafe metadata")
        if self.workspace_kind == REAL:
            parts = relative(self.project_path)
            if (
                len(parts) < 2
                or not self.gitlab_project_id
                or not self.remote_origin
                or self.project_path.endswith(".git")
                or not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", p) for p in parts)
            ):
                raise ValueError("incomplete repository")
            if self.baseline is not None and not re.fullmatch(
                "[0-9a-f]{40}|[0-9a-f]{64}", self.baseline
            ):
                raise ValueError("invalid baseline")
        elif self.project_path or self.remote_origin or self.gitlab_project_id:
            raise ValueError("template must stay offline")
        if self.status == "INTEGRATION_ONLY" and self.repo_role != self.status:
            raise ValueError("contradictory access")
        return self

    @property
    def modifiable(self):
        return self.repo_role == "MODIFIABLE" and self.status == "READY"

    @property
    def transport(self):
        return HTTP if (self.remote_origin or "").startswith("http:") else HTTPS

    @property
    def revision(self):
        if self.workspace_kind == TEMPLATE or self.baseline:
            return self.baseline
        # Branch-only registrations acquire a concrete head at PLAN.
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def legacy(self):
        return dict(
            self.model_dump(), target_branch=self.default_target_branch, node=self.node_selector
        )

    def wire(self):
        return dict(
            repo_key=self.repo_key,
            display_name=self.display_name,
            repo_role=self.repo_role,
            workspace_kind=self.workspace_kind,
            baseline=self.baseline,
            status=self.status,
            target_branch=self.default_target_branch,
            node=self.node_selector,
            remote_origin_redacted=self.remote_origin,
            project_path=self.project_path,
            transport_policy=self.transport,
        )


def registry(project):
    """Legacy aliases may coexist only when they describe exactly the same scope."""
    from ..api.lab import FILES

    result = {}
    seen = set()
    remotes = set()
    config = project.admission or {}
    pin = config.get("controlled_http_origin") if config.get("transport_policy") == HTTP else None
    try:
        raw = json.loads(project.repos_json)
        if not isinstance(raw, list):
            raise ValueError()
        if raw:
            identifier(project.id)
        for src in raw:
            row = dict(src)
            key = row["repo_key"]
            row.setdefault("display_name", key)
            row.setdefault("workspace_kind", TEMPLATE if project.id == "mall-core" else REAL)
            row.setdefault("status", "READY")
            row.setdefault(
                "repo_role",
                "INTEGRATION_ONLY" if row["status"] == "INTEGRATION_ONLY" else "MODIFIABLE",
            )
            for old, new in (("target_branch", "default_target_branch"), ("node", "node_selector")):
                if old in row and row.setdefault(new, row[old]) != row.pop(old):
                    raise ValueError()
            if row["workspace_kind"] == REAL:
                if not origin_allowed(row.get("remote_origin"), pin):
                    fail(422, "GITLAB_HTTP_POLICY_VIOLATION", policy_reason="ORIGIN")
            elif project.id != "mall-core" or (
                key not in FILES and row["repo_role"] != "INTEGRATION_ONLY"
            ):
                raise ValueError()
            repo = Repository.model_validate(row)
            name = repo.repo_key.casefold()
            if name in seen:
                raise ValueError()
            seen.add(name)
            if repo.workspace_kind == REAL:
                aliases = {
                    (repo.remote_origin, v)
                    for v in (repo.project_path.casefold(), repo.gitlab_project_id)
                }
                if aliases & remotes:
                    raise ValueError()
                remotes.update(aliases)
            result[key] = repo
        if len({r.workspace_kind for r in result.values()}) > 1:
            raise ValueError()
    except (KeyError, ValueError, TypeError, ValidationError):
        fail(422, missing_items=["project_repositories"])
    return result


def real(project):
    return any(repo.workspace_kind == REAL for repo in registry(project).values())


def preview_mode(project):
    mode = (project.admission or {}).get("preview_mode", HEADLESS if real(project) else MANAGED)
    if mode not in (HEADLESS, MANAGED):
        fail(422, missing_items=["preview_mode"])
    return mode


def settings(project):
    repos = registry(project)
    single = len(repos) == 1 and next(iter(repos.values())).repo_role == "MODIFIABLE"
    return dict(
        repo_topology="SINGLE_REPO" if single else "MULTI_REPO",
        preview_mode=preview_mode(project),
        transport_policy=HTTP if any(r.transport == HTTP for r in repos.values()) else HTTPS,
    )


def binding(project):
    from ..api.control import fingerprint

    return fingerprint(
        [
            [r.model_dump() for r in registry(project).values()],
            preview_mode(project),
            (project.admission or {}).get("command_profile"),
        ]
    )
