"""One explicit, read-only project check. Never a delivery adapter or a registered probe."""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from urllib.parse import quote

import httpx

from ..ai.drivers.live import unique
from ..diagnostics import PrivateDict, private_requests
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
        require(
            isinstance(self.actor, str)
            and 0 < len(self.actor) <= 64
            and self.actor.isprintable()
            and not any(c.isspace() for c in self.actor)
            and self.actor.casefold() not in DEMO
        )
        ids = (
            self.project_id,
            self.human_id,
            self.bot,
            self.token_id,
            self.observer_bot,
            self.observer_id,
        )
        require(all(type(i) is int and i > 0 for i in ids))
        require(len({self.human_id, self.bot, self.observer_bot}) == 3)
        require(self.token_id != self.observer_id and self.token != self.observer)
        for value in (self.token, self.observer):
            require(
                isinstance(value, str)
                and value.isascii()
                and value.isprintable()
                and " " not in value
                and len(value) >= 16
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
            require(type(data["id"]) is int and type(data["user_id"]) is int)
            require(date.fromisoformat(data["expires_at"]) > datetime.now(UTC).date())
            require(not data.get("member_role_id"))
            if observer and path != f"{ROOT}/access_tokens/{b.token_id}":
                require(data["id"] == b.observer_id and data["user_id"] == b.observer_bot)
                require(data.get("role", "Maintainer") == "Maintainer")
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
