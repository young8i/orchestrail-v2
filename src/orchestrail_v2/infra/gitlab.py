"""GitLab identity and branch policy. Live delivery stays scoped to mall-core."""

import json
import os
import re
import ssl
from datetime import UTC, date, datetime

import httpx

from orchestrail_v2.ai.drivers.live import unique
from orchestrail_v2.api import lab
from orchestrail_v2.api.errors import fail
from orchestrail_v2.delivery.builtin_gitlab import BuiltinGitLabDeliveryService
from orchestrail_v2.delivery.port import RepoDeliveryRequest

from ..diagnostics import PrivateDict, private_requests


def require(condition):
    if not condition:
        raise ValueError("unverified GitLab policy")


def mapping(name):
    try:
        data = json.loads(os.environ[name], object_pairs_hook=unique)
    except (ValueError, RecursionError):
        data = None
    require(isinstance(data, dict) and data)
    return PrivateDict(data)


def check_token(data):
    require(
        data["active"] is True
        and data["revoked"] is False
        and type(data["id"]) is int
        and type(data["user_id"]) is int
        and isinstance(data["scopes"], list)
        and sorted(data["scopes"]) == ["api", "write_repository"]
        and not data.get("granular_scopes")
        and (
            not data.get("expires_at")
            or date.fromisoformat(data["expires_at"]) > datetime.now(UTC).date()
        )
    )


def branch_user_ok(identity, uid):
    return (
        identity["id"] == uid
        and identity["state"] == "active"
        and identity["bot"] is False
        and identity.get("locked", False) is False
    )


class _LiveGitLabTransport:
    def __init__(self):
        self.base = os.environ["ORCHESTRAIL_GITLAB_BASE_URL"].rstrip("/")
        require(re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", self.base))
        self.projects = mapping("ORCHESTRAIL_GITLAB_PROJECTS")
        self.users = mapping("ORCHESTRAIL_GITLAB_USERS")
        require(
            self.projects.keys() <= lab.FILES.keys()
            and all(
                name.strip() == name and name and type(uid) is int and uid > 0
                for name, uid in self.users.items()
            )
            and len(set(self.users.values())) == len(self.users)
        )
        for key, p in self.projects.items():
            require(
                re.fullmatch(r"(?:[\w-][\w.-]*/)+[\w-][\w.-]*", p["path"])
                and all(type(p[k]) is int and p[k] > 0 for k in ("id", "bot", "token_id"))
                and p["bot"] not in self.users.values()
            )
        ca = os.getenv("ORCHESTRAIL_GITLAB_CA_BUNDLE") or None
        self.admin_check = os.getenv("ORCHESTRAIL_MN01_ADMIN_CHECK")
        if self.admin_check is not None:
            require(
                self.admin_check == "statistics-403"
                and self.base == "https://127.0.0.1:19443"
                and ca
                and set(self.projects) == {"order-api", "shop-web"}
                and all(p["path"] == "mall-core/" + k for k, p in self.projects.items())
                and all(
                    len({p[k] for p in self.projects.values()}) == 2
                    for k in ("id", "bot", "token_id")
                )
            )
        self.protection = [self.base, self.projects, self.users]
        if self.admin_check:
            self.protection.append(self.admin_check)
        self.http = httpx.Client(
            verify=ssl.create_default_context(cafile=ca), timeout=4, trust_env=False
        )
        self.service = BuiltinGitLabDeliveryService(
            gitlab_base_url=self.base,
            credential_provider=self.secret,
            http_client=self.http,
            timeout_seconds=15,
            projects={k: p["path"] for k, p in self.projects.items()},
            ca_bundle=ca,
        )

    def secret(self, key):
        return "oauth2", os.environ["ORCHESTRAIL_GITLAB_TOKEN_" + key.upper().replace("-", "_")]

    def observer(self, key):
        prefix = "ORCHESTRAIL_GITLAB_OBSERVER"
        require(key in self.projects)
        slots = {k: prefix + "_" + k.upper().replace("-", "_") for k in lab.FILES}
        if not any(name in os.environ for name in slots.values()):
            return os.environ[prefix]
        require(prefix not in os.environ and set(self.projects) == set(slots))
        values = {k: os.environ[name] for k, name in slots.items()}
        require(all(values.values()) and len(set(values.values())) == len(slots))
        return values[key]

    def get(self, key, path, observer=False):
        token = self.observer(key) if observer else self.secret(key)[1]
        require(
            bool(token)
            and token.isascii()
            and token.isprintable()
            and not any(c.isspace() for c in token)
        )
        res = self.service._read(self.base + "/api/v4/" + path, headers=PrivateDict({"PRIVATE-TOKEN": token}))
        require(200 <= res.status_code < 300)
        require(
            not res.headers.get("x-next-page") and 'rel="next"' not in res.headers.get("link", "")
        )
        return res.json()

    def verify_admin_denial(self, key):
        # This proves a current capability denial, never an account attribute.
        url = self.base + "/api/v4/application/statistics"
        with private_requests():
            response = self.http.get(url, headers=PrivateDict({"PRIVATE-TOKEN": self.secret(key)[1]}))
        require(
            response.status_code == 403
            and str(response.url) == url
            and response.headers.get("content-type", "").split(";")[0] == "application/json"
            and response.headers.get("x-request-id")
            and json.loads(response.headers.get("x-gitlab-meta", "{}")).get("correlation_id")
            == response.headers["x-request-id"]
            and response.json() == {"message": "403 Forbidden"}
        )

    def project_root(self, key):
        return f"projects/{self.projects[key]['id']}"

    @property
    def project_observer(self):
        return "ORCHESTRAIL_GITLAB_OBSERVER" not in os.environ


class GitLabPolicy:
    """Shared read-only checks. Only LiveGitLab supplies delivery operations."""

    def verify(self, key, user):
        require(user in self.users and key in self.projects)
        p = self.projects[key]
        root = self.project_root(key)

        def read(path):
            return self.get(key, root + path, True)

        observer = self.get(key, "personal_access_tokens/self", True)
        require(
            observer["active"] is True
            and observer["revoked"] is False
            and observer["scopes"] == ["read_api"]
            and not observer.get("granular_scopes")
            and type(observer["user_id"]) is int
            and observer["user_id"] not in self.users.values()
            and all(observer["user_id"] != project["bot"] for project in self.projects.values())
        )
        if self.project_observer:
            # Scope alone cannot establish that this bot belongs to this project.
            require(type(observer["id"]) is int and observer["id"] > 0)
            own = read("/access_tokens/" + str(observer["id"]))
            require(
                own["id"] == observer["id"]
                and own["user_id"] == observer["user_id"]
                and type(own["access_level"]) is int
                and own["access_level"] == 40
                and own["scopes"] == ["read_api"]
                and own["active"] is True
                and own["revoked"] is False
                and not own.get("granular_scopes")
                and own["user_id"] not in self.users.values()
            )
        me = self.get(key, "personal_access_tokens/self")
        bound = read("/access_tokens/" + str(p["token_id"]))
        for token in (me, bound):
            check_token(token)
            require(token["id"] == p["token_id"] and token["user_id"] == p["bot"])
        require(
            type(bound["access_level"]) is int
            and bound["access_level"] == 30
            and bound.get("role", "Developer") == "Developer"
            and not bound.get("member_role_id")
        )
        principal = self.get(key, "user")
        require(
            principal["id"] == p["bot"]
            and principal["bot"] is True
            and principal["state"] == "active"
            and principal.get("locked", False) is False
        )
        pilot = self.admin_check is not None
        if pilot or "is_admin" not in principal:
            identity = self.get(key, f"users/{p['bot']}", True)
            require(identity["id"] == p["bot"] and identity["state"] == "active")
            if not pilot or "is_admin" in identity:
                require(identity.get("is_admin") is False)
        if "is_admin" in principal:
            require(principal["is_admin"] is False)
        project = self.get(key, root)
        require(
            project["id"] == p["id"]
            and project["path_with_namespace"] == p["path"]
            and project["archived"] is False
            and project["default_branch"] == "main"
        )
        for uid in (p["bot"], self.users[user]):
            require(type(uid) is int and uid > 0)
            member = read(f"/members/all/{uid}")
            require(
                member["id"] == uid
                and type(member["access_level"]) is int
                and member["state"] == "active"
                and not member.get("member_role_id")
                and (
                    not member.get("expires_at")
                    or date.fromisoformat(member["expires_at"]) > datetime.now(UTC).date()
                )
                and not member.get("locked")
                and member.get("membership_state", "active") == "active"
            )
            require(
                member["access_level"] == 30
                if uid == p["bot"]
                else member["access_level"] in (30, 40, 50)
            )
        require(self.users[user] != p["bot"])
        require(
            branch_user_ok(self.get(key, "users/" + str(self.users[user]), True), self.users[user])
        )
        branch = self.get(key, root + "/repository/branches/main")
        require(branch["protected"] is True and branch["can_push"] is False)
        rules = read("/protected_branches?per_page=100")
        require(any(r["name"] == "main" for r in rules))
        from orchestrail_v2.api.drill190 import scope

        drill = scope(self)
        if drill:
            require(pilot and self.project_observer)
            target = self.get(key, root + "/repository/branches/" + drill.target)
            require(target["protected"] is True and target["can_push"] is False)
            require(sum(r["name"] == drill.target for r in rules) == 1)
        for rule in rules:
            require("*" not in rule["name"] and not rule["name"].startswith("orchestrail/"))
            if rule["name"] == "main" or (drill and rule["name"] == drill.target):
                if pilot:
                    require(rule.get("allow_force_push") is False)
                for kind in ("push_access_levels", "merge_access_levels"):
                    require(rule[kind])
                    for level in rule[kind]:
                        require(
                            level["access_level"] in (0, 40, 50)
                            and not any(
                                level.get(f)
                                for f in (
                                    "user_id",
                                    "group_id",
                                    "deploy_key_id",
                                    "member_role_id",
                                )
                            )
                        )
        if pilot:
            self.verify_admin_denial(key)
        return True


class LiveGitLab(_LiveGitLabTransport, GitLabPolicy):
    live = True
    denied = frozenset()

    def credentials(self, key, user):
        try:
            if self.verify(key, user) is True:
                return True
        except Exception:
            pass
        fail(
            422,
            "REAL_DELIVERY_NOT_ENABLED",
            project_id="mall-core",
            missing_items=["gitlab_policy"],
        )

    def readable(self, key, user):
        try:
            uid = self.users[user]
            m = self.get(key, f"projects/{self.projects[key]['id']}/members/all/{uid}", True)
            return m["id"] == uid and m["state"] == "active" and m["access_level"] >= 20
        except Exception:
            return False

    def seed(self, run, key, head):
        require(key in self.projects)

    def prepare(self, run, key, user):
        from orchestrail_v2.api.drill190 import scope, target

        drill = scope(self)
        if drill:
            require(run == drill.run and user == "wang" and key in lab.FILES)
        destination = target(self)
        self.credentials(key, user)
        path = lab.tree(run, key)
        if not path.exists():
            base = path.with_name(key + ".base")
            base.mkdir(parents=True, exist_ok=True)
            lab.git(base, "init", "-b", "bootstrap")
            self.service.fetch_main(base, key, target=destination)
            require(
                lab.git(base, "ls-tree", destination).startswith("100644 blob ")
                and lab.git(base, "ls-tree", "--name-only", destination) == lab.FILES[key]
            )
            lab.git(base, "worktree", "add", "--detach", str(path), destination)
        return path

    def head(self, run, key, branch):
        return self.service.fetch_branch_head(self.projects[key]["path"], branch, repo_key=key)

    def history_count(self, run, key, expected, actual):
        return len(
            self.service.commit_history(self.projects[key]["path"], expected, actual, repo_key=key)
        )

    def request(self, run, row, branch):
        from orchestrail_v2.api.drill190 import target

        k = row.repo_key
        destination = target(self)
        if row.target_branch != destination:
            raise ValueError("target mismatch")
        path = self.projects[k]["path"]
        return RepoDeliveryRequest(
            row.delivery_id,
            row.task_id,
            row.revision_id,
            k,
            str(lab.tree(run, k)),
            self.base + "/" + path + ".git",
            path,
            branch,
            destination,
            row.tested_commit,
            "Pilot " + k,
            "Tested " + row.tested_commit + " previous " + (row.previous_mr_ref or ""),
            frozen_target_head=row.target_head if destination != "main" else None,
        )

    def perform(self, req, kind, previous):
        from orchestrail_v2.api.drill190 import check_request

        check_request(self, req, kind, previous)
        if kind == "PUSH":
            return self.service.push_branch(req)
        return self.service.upsert_mr(req, previous=previous)


def configured(sandbox):
    if (
        not sandbox
        and os.getenv("ORCHESTRAIL_GITLAB_BASE_URL")
        and os.getenv("ORCHESTRAIL_EXECUTION") == "true"
    ):
        try:
            return LiveGitLab()
        except Exception:
            return None


def enabled(project):
    return (
        project is not None
        and project.id == "mall-core"
        and isinstance(project.admission, dict)
        and project.admission.get("real_delivery_allowed") is True
    )


def allowed(project, user, git, keys):
    """No cached authority. Evaluate only the logged-in human and the bound repositories."""
    if not enabled(project) or not isinstance(git, LiveGitLab) or not keys:
        return False
    try:
        return all(git.verify(key, user) is True for key in sorted(keys))
    except Exception:
        return False


def require_delivery(w, keys, *, submitting=False):
    from ..api.local_gitlab import LocalGitLab

    git = w.request.app.state.pilot if hasattr(w, "request") else w.db.info.get("pilot")
    # The isolated bare-repository fixture cannot address HTTPS remotes. Legacy
    # offline tests may also plan an inert REAL revision without a transport.
    admission = w.project.admission or {}
    if (
        isinstance(admission, dict)
        and "real_delivery_allowed" not in admission
        and (
            type(git) is LocalGitLab or (submitting and git is None and w.request.app.state.sandbox)
        )
    ):
        return
    if git is not w.db.info.get("pilot") or not allowed(w.project, w.actor["id"], git, keys):
        fail(
            422,
            "REAL_DELIVERY_NOT_ENABLED",
            project_id=w.project.id,
            missing_items=["gitlab_policy" if enabled(w.project) else "real_delivery_allowed"],
        )
