"""Shared strict identity and credential binding, with the original opt-in read-only check."""

import json
import os
import ssl
from pathlib import Path
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from urllib.parse import quote

import httpx

from ..ai.drivers.live import unique
from ..diagnostics import PrivateDict, private_requests
from ..workspace import registry
from ..workspace.platform import check_private, child
from .gitlab import GitLabPolicy, require

ORIGIN = "http://10.67.76.72:8888"
PROJECT = "crb/hospital_case_management"
ROOT = "projects/" + quote(PROJECT, safe="")
SELF = "personal_access_tokens/self"
RULES = ROOT + "/protected_branches?per_page=100"
DEMO = {
    "wang",
    "li",
    "ops",
    "security",
    "audit",
    "manager",
    "admin",
    "developer196",
    "security196",
    "audit196",
    "ops196",
    "device-196",
}


def named_actor(value):
    if not isinstance(value, str) or not value.isprintable() or not 0 < len(value) <= 128:
        return False
    normalized = unicodedata.normalize("NFKC", value).casefold()
    aliases = re.split(r"[@\\/:]", normalized)
    return (
        not any(c.isspace() for c in normalized)
        and not DEMO.intersection(aliases)
        and not normalized.startswith(("mn01-pilot-", "demo-", "demo_"))
        and normalized != "demo"
    )


def check_binding(users, bot, token_id, observer_bot, observer_id, token, observer):
    require(users and all(named_actor(name) for name in users))
    require(len({name.casefold() for name in users}) == len(users))
    ids = (*users.values(), bot, observer_bot)
    require(all(type(i) is int and i > 0 for i in (*ids, token_id, observer_id)))
    require(len(set(ids)) == len(ids))
    require(token_id != observer_id and token != observer)
    for value in (token, observer):
        require(
            isinstance(value, str)
            and value.isascii()
            and value.isprintable()
            and " " not in value
            and len(value) >= 16
        )


def token_evidence(data, project, observed):
    require(type(data["id"]) is int and type(data["user_id"]) is int)
    require(date.fromisoformat(data["expires_at"]) > datetime.now(UTC).date())
    require(data.get("member_role_id") is None)
    if observed:
        require(data["id"] == project["observer_id"] and data["user_id"] == project["observer_bot"])
        require(data.get("role", "Maintainer") == "Maintainer")
        require(type(data.get("access_level", 40)) is int and data.get("access_level", 40) == 40)
    else:
        require(data.get("role", "Developer") == "Developer")
        require(type(data.get("access_level", 30)) is int and data.get("access_level", 30) == 30)


@dataclass(frozen=True, repr=False, slots=True)
class Binding:
    origin: str
    project: str
    project_id: int
    actor: str
    human_id: int
    bot: int
    token_id: int
    observer_bot: int
    observer_id: int
    token: str
    observer: str

    def __post_init__(self):
        require(self.origin == ORIGIN and self.project == PROJECT)
        require(type(self.project_id) is int and self.project_id > 0)
        require(isinstance(self.actor, str) and len(self.actor) <= 64)
        check_binding(
            {self.actor: self.human_id},
            self.bot,
            self.token_id,
            self.observer_bot,
            self.observer_id,
            self.token,
            self.observer,
        )


class _ProjectCheck(GitLabPolicy):
    admin_check = None
    project_observer = True

    def __init__(self, binding, *, allow_http=False):
        require(allow_http is True and type(binding) is Binding)
        self.binding = b = binding
        self.users = PrivateDict({b.actor: b.human_id})
        self.projects = PrivateDict(
            {PROJECT: dict(id=b.project_id, path=PROJECT, bot=b.bot, token_id=b.token_id)}
        )
        self.http = httpx.Client(timeout=4, trust_env=False, follow_redirects=False)

    def project_root(self, key):
        require(key == PROJECT)
        return ROOT

    def get(self, key, path, observer=False):
        b = self.binding
        require(key == PROJECT)
        # Bind every route to its credential before constructing the request.
        if observer:
            require(
                path
                in {
                    SELF,
                    "user",
                    RULES,
                    f"users/{b.bot}",
                    f"users/{b.human_id}",
                    f"{ROOT}/access_tokens/{b.observer_id}",
                    f"{ROOT}/access_tokens/{b.token_id}",
                    f"{ROOT}/members/all/{b.bot}",
                    f"{ROOT}/members/all/{b.human_id}",
                }
            )
        else:
            require(path in {SELF, "user", ROOT, ROOT + "/repository/branches/main"})
        headers = PrivateDict({"PRIVATE-TOKEN": b.observer if observer else b.token})
        # Explicit requests do not merge cookies set by earlier responses.
        url = ORIGIN + "/api/v4/" + path
        with private_requests():
            response = self.http.send(httpx.Request("GET", url, headers=headers))
        require(
            response.status_code == 200
            and str(response.url) == url
            and not response.headers.get("x-next-page")
            and "next" not in response.links
        )
        data = json.loads(response.content, object_pairs_hook=unique)
        if path == SELF or path.startswith(ROOT + "/access_tokens/"):
            token_evidence(
                data,
                dict(observer_id=b.observer_id, observer_bot=b.observer_bot),
                observer and path != f"{ROOT}/access_tokens/{b.token_id}",
            )
        elif path == RULES:
            main = [rule for rule in data if rule["name"] == "main"]
            require(len(main) == 1 and main[0]["allow_force_push"] is False)
            for kind in ("push_access_levels", "merge_access_levels"):
                require(all(type(level["access_level"]) is int for level in main[0][kind]))
        elif path.endswith("/branches/main"):
            require(data["name"] == "main")
        else:
            require(type(data["id"]) is int)
        return data

    def check(self):
        b = self.binding
        identity = self.get(PROJECT, "user", True)
        require(
            identity["id"] == b.observer_bot
            and identity["bot"] is True
            and identity["state"] == "active"
            and identity.get("locked", False) is False
            and identity["is_admin"] is False
        )
        return self.verify(PROJECT, b.actor)


def preflight(binding, *, allow_http=False):
    """A separate caller must opt in on each invocation. Never expose a failed response."""
    try:
        check = _ProjectCheck(binding, allow_http=allow_http)
        with check.http:
            return check.check() is True
    except Exception:
        return False


def _read_private(path):
    check_private(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as handle:
        check_private(path, descriptor=handle.fileno())
        data = handle.read(65537)
    require(0 < len(data) <= 65536)
    return data.decode().strip()


def _load_project(folder):
    check_private(folder, directory=True)
    key = registry.identifier(folder.name)
    data = json.loads(_read_private(folder / "project.json"), object_pairs_hook=unique)
    require(isinstance(data, dict) and data["project_id"] == key and key != "mall-core")
    require(
        set(data)
        <= {
            "project_id",
            "org_id",
            "name",
            "policy_version",
            "origin",
            "transport_policy",
            "repos",
            "users",
            "real_delivery_allowed",
            "admission",
        }
    )
    require(type(data.get("real_delivery_allowed", False)) is bool)
    require(isinstance(data["repos"], list) and data["repos"] and isinstance(data["users"], dict))
    files = {"project.json"}
    data["users"] = PrivateDict(data["users"])
    pairs = data["credentials"] = PrivateDict()
    for row in data["repos"]:
        repo = registry.identifier(row["repo_key"])
        require(repo not in pairs)
        pairs[repo] = PrivateDict()
        for role in ("delivery", "observer"):
            slot = role + "." + repo
            files.add(slot)
            pairs[repo][role] = _read_private(child(folder, slot))
    bundle = folder / "ca.pem"
    if bundle.exists():
        require(data.get("transport_policy", registry.HTTPS) == registry.HTTPS)
        certificate = _read_private(bundle)
        require("PRIVATE KEY" not in certificate)
        ssl.create_default_context(cadata=certificate)
        files.add("ca.pem")
        data["ca_bundle"] = str(bundle)
    require({p.name for p in folder.iterdir()} == files)
    return PrivateDict(data)


def load_projects(root):
    """Read only the private projects directory. Never expose parse failures or filenames."""
    try:
        directory = Path(root)
        require(directory.is_absolute() and directory.resolve() == directory)
        require(directory.parts[-3:] == ("private", "infra", "projects"))
        for path in (directory.parent.parent, directory.parent, directory):
            check_private(path, directory=True)
        projects = PrivateDict()
        identities = set()
        materials = set()
        for folder in sorted(directory.iterdir()):
            config = _load_project(folder)
            for row in config["repos"]:
                aliases = {
                    (config["origin"], row["gitlab_project_id"]),
                    (config["origin"], row["project_path"].casefold()),
                }
                require(identities.isdisjoint(aliases))
                identities.update(aliases)
                for value in config["credentials"][row["repo_key"]].values():
                    require(value not in materials)
                    materials.add(value)
            projects[folder.name] = config
        require(projects)
        return projects
    except Exception:
        pass
    raise ValueError("invalid private project installation")
