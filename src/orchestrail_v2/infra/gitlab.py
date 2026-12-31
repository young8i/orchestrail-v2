"""GitLab identity and branch policy. Project-scoped delivery and the isolated demo transport."""

import json
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path
from threading import RLock
import os
import re
import ssl
from datetime import UTC, date, datetime
from urllib.parse import quote, unquote
from fastapi import HTTPException

import httpx

from orchestrail_v2.ai.drivers.live import unique
from orchestrail_v2.api import lab
from orchestrail_v2.api.errors import fail
from orchestrail_v2.delivery.builtin_gitlab import (
    BuiltinGitLabDeliveryService,
    TransportViolation,
    checked_json,
    check_origin,
)
from ..workspace import registry, git as mirrors
from ..workspace.platform import relative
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
    def __init__(
        self, *, origin=None, transport_policy=registry.HTTPS, controlled_http_origin=None
    ):
        self.base = origin or os.environ["ORCHESTRAIL_GITLAB_BASE_URL"].rstrip("/")
        if origin is None:
            require(re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", self.base))
        check_origin(self.base, transport_policy, controlled_http_origin)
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
            verify=ssl.create_default_context(cafile=ca),
            timeout=4,
            trust_env=False,
            follow_redirects=False,
        )
        self.service = BuiltinGitLabDeliveryService(
            gitlab_base_url=self.base,
            credential_provider=self.secret,
            http_client=self.http,
            timeout_seconds=15,
            projects={k: p["path"] for k, p in self.projects.items()},
            ca_bundle=ca,
            transport_policy=transport_policy,
            controlled_http_origin=controlled_http_origin,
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
        res = self.service._read(
            self.base + "/api/v4/" + path, headers=PrivateDict({"PRIVATE-TOKEN": token})
        )
        require(200 <= res.status_code < 300)
        require(
            not res.headers.get("x-next-page") and 'rel="next"' not in res.headers.get("link", "")
        )
        return checked_json(res)

    def verify_admin_denial(self, key):
        # This proves a current capability denial, never an account attribute.
        url = self.base + "/api/v4/application/statistics"
        self.service._bound()
        if self.base != self.service._origin:
            raise TransportViolation("ORIGIN")
        with private_requests():
            request = httpx.Request(
                "GET", url, headers=PrivateDict({"PRIVATE-TOKEN": self.secret(key)[1]})
            )
            response = self.http.send(request, follow_redirects=False, auth=None)
        if response.is_redirect:
            raise TransportViolation("REDIRECT")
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


def protected_target(branch, rules, target):
    if (
        branch.get("name") != target
        or branch.get("protected") is not True
        or branch.get("can_push") is not False
        or not isinstance(rules, list)
    ):
        return False
    matches = [r for r in rules if r["name"] == target]
    if len(matches) != 1 or matches[0].get("allow_force_push") is not False:
        return False
    if any(
        any(c in rule["name"] for c in "*?[") or rule["name"].startswith("orchestrail/")
        for rule in rules
    ):
        return False
    for kind in ("push_access_levels", "merge_access_levels"):
        levels = matches[0].get(kind)
        if not levels or any(
            type(level.get("access_level")) is not int
            or level["access_level"] not in (0, 40, 50)
            or any(
                level.get(k) is not None
                for k in ("user_id", "group_id", "deploy_key_id", "member_role_id")
            )
            for level in levels
        ):
            return False
    return True


class GitLabPolicy:
    """Shared D2 checks. The isolated demo retains its historical target and admin proof."""

    strict = False

    def verify(self, key, user, mark=lambda index: None):
        require(user in self.users and key in self.projects)
        p = self.projects[key]
        root = self.project_root(key)
        strict = self.strict
        destination = p["target_branch"] if strict else lab.TEMPLATE_BRANCH

        def read(path):
            return self.get(key, root + path, True)

        mark(1)
        if strict:
            principal = self.get(key, "user", True)
            require(
                principal["id"] == p["observer_bot"]
                and principal["bot"] is True
                and principal["is_admin"] is False
                and principal["state"] == "active"
                and principal.get("locked", False) is False
            )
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
        mark(2)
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
            and (
                strict
                or (project["archived"] is False and project["default_branch"] == destination)
            )
        )
        if strict and project["archived"] is not False:
            mark(3)
            self.invalid_target(key)
        levels = {p["bot"]: (30,), self.users[user]: (30, 40, 50)}
        if strict:
            levels[p["observer_bot"]] = (40,)
        for uid, permitted in levels.items():
            mark(4 if uid == self.users[user] else 2 if uid == p["bot"] else 1)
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
            require(member["access_level"] in permitted)
        mark(4)
        require(self.users[user] != p["bot"])
        human = self.get(key, "users/" + str(self.users[user]), True)
        require(branch_user_ok(human, self.users[user]))
        if strict:
            from .gitlab_transition import named_actor

            require(named_actor(human.get("username", user)))
        mark(3)
        branch = self.get(key, root + "/repository/branches/" + quote(destination, safe=""))
        rules = read("/protected_branches?per_page=100")
        if strict:
            if not protected_target(branch, rules, destination):
                self.invalid_target(key)
            return True
        require(branch["protected"] is True and branch["can_push"] is False)
        require(any(r["name"] == destination for r in rules))
        from orchestrail_v2.api.drill190 import scope

        drill = scope(self)
        if drill:
            require(pilot and self.project_observer)
            target = self.get(key, root + "/repository/branches/" + drill.target)
            require(target["protected"] is True and target["can_push"] is False)
            require(sum(r["name"] == drill.target for r in rules) == 1)
        for rule in rules:
            require("*" not in rule["name"] and not rule["name"].startswith("orchestrail/"))
            if rule["name"] == destination or (drill and rule["name"] == drill.target):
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


def file_route(root, path, ref):
    relative(path)
    if "%" in path:
        raise TransportViolation("PROJECT_PATH")
    return root + "/repository/files/" + quote(path, safe="") + "/raw?ref=" + quote(ref, safe="")


CHECKS = (
    ("TRANSPORT_SECURITY", "传输安全", "已锁定原点、禁代理和跳转", "UPSTREAM_UNREACHABLE_OR_401",
     "检查 GitLab 地址、网络和企业 CA，再重新核验"),
    ("OBSERVER_BOT_POLICY", "观察机器人权限", "观察机器人仅具项目级只读权限", "OBSERVER_SCOPE_TOO_WIDE",
     "检查观察机器人身份、有效期和 Maintainer 项目角色，仅授予 read_api"),
    ("DELIVERY_BOT_POLICY", "交付机器人权限", "交付机器人满足最小权限", "DELIVERY_BOT_POLICY_INVALID",
     "检查交付机器人有效期和 Developer 项目角色，仅授予 api 与 write_repository"),
    ("TARGET_BRANCH_PROTECTION", "目标分支保护", "目标分支受保护且禁止直推", "TARGET_BRANCH_UNPROTECTED",
     "关闭强推和通配规则，并限制目标分支推送权限"),
    ("HUMAN_MEMBER_MAPPING", "实名开发者成员", "实名成员资格已通过", "HUMAN_NOT_PROJECT_MEMBER",
     "核对实名成员标识、项目角色和有效期"),
    ("R1_COMMAND_PROFILE", "受控命令与文件摘要", "命令与受审文件摘要一致", "R1_REVIEWED_FILE_MISMATCH",
     "核实工作目录和文件内容，重新审核并录入摘要"),
)


def diagnosis(key, entry, failed=None, completed=()):
    checks = []
    for index, (code, label, summary, reason, fix) in enumerate(CHECKS):
        ok = failed is None or (index in completed and index != failed)
        bad = index == failed
        checks.append(dict(
            check_code=code, label=label, status="PASS" if ok else "FAIL" if bad else "SKIPPED",
            reason_code=reason if bad else None, remediation=fix if bad else None,
            summary=summary if ok else "核验未通过" if bad else "前置检查未通过，已跳过",
        ))
    return dict(repo_key=key, project_path=entry["path"], target_branch=entry["target_branch"],
                status="PASS" if failed is None else "FAIL", checks=checks)


class GenericGitLabAdapter(GitLabPolicy):
    """One private installation per project. Never dispatch on repo key alone."""

    live = project_observer = strict = True
    admin_check = None
    denied = frozenset()

    def __init__(self, config, *, managed=False):
        from .gitlab_transition import check_binding

        self.project = registry.identifier(config["project_id"])
        self.org = registry.identifier(config["org_id"])
        self.base = config["origin"]
        self.policy = config.get("transport_policy", registry.HTTPS)
        pin = self.base if self.policy == registry.HTTP else None
        check_origin(self.base, self.policy, pin)
        self.users = PrivateDict(config["users"])
        self.projects = PrivateDict()
        self._pairs = PrivateDict()
        self.write_enabled = config.get("real_delivery_allowed") is True
        unique_fields = (set(), set(), set(), set(), set())
        for repo in config["repos"]:
            key = registry.identifier(repo["repo_key"])
            require(key not in self.projects)
            entry = PrivateDict(
                path=repo["project_path"],
                id=repo["gitlab_project_id"],
                target_branch=registry.branch(repo["target_branch"]),
                role=repo.get("repo_role", "MODIFIABLE"),
                bot=repo["bot_user_id"],
                token_id=repo["delivery_token_id"],
                observer_bot=repo["observer_bot_id"],
                observer_id=repo["observer_token_id"],
            )
            require(type(entry["id"]) is int and entry["id"] > 0)
            require(entry["role"] in ("MODIFIABLE", "INTEGRATION_ONLY"))
            pair = PrivateDict(config["credentials"][key])
            check_binding(
                self.users,
                entry["bot"],
                entry["token_id"],
                entry["observer_bot"],
                entry["observer_id"],
                pair["delivery"],
                pair["observer"],
            )
            fields = (
                {entry["id"]},
                {entry["path"].casefold()},
                {entry["bot"], entry["observer_bot"]},
                {entry["token_id"], entry["observer_id"]},
                {pair["delivery"], pair["observer"]},
            )
            for seen, values in zip(unique_fields, fields, strict=True):
                require(seen.isdisjoint(values))
                seen.update(values)
            self.projects[key] = entry
            self._pairs[key] = pair
        require(self.projects and self.project != "mall-core")
        require(set(self.projects) == set(config["credentials"]))
        self.protection = PrivateDict(
            project=self.project,
            org=self.org,
            origin=self.base,
            policy=self.policy,
            projects=self.projects,
            users=self.users,
        )
        self.service = BuiltinGitLabDeliveryService(
            gitlab_base_url=self.base,
            transport_policy=self.policy,
            controlled_http_origin=pin,
            credential_provider=self.secret,
            ca_bundle=config.get("ca_bundle"),
            ca_pem=config.get("ca_bundle_pem"),
            managed=managed,
            timeout_seconds=15,
            projects={k: p["path"] for k, p in self.projects.items()},
            targets={k: p["target_branch"] for k, p in self.projects.items()},
            project_ids={k: p["id"] for k, p in self.projects.items()},
        )
        self.http = self.service._http

    @classmethod
    def for_draft(cls, key, branch, connection, pair):
        """Ephemeral read-only binding. There are no invented bot identities."""
        adapter = cls.__new__(cls)
        adapter.draft = True
        adapter.base = connection.origin
        adapter.policy = connection.transport_policy
        entry = dict(id=connection.gitlab_project_id, path=connection.project_path,
                     target_branch=branch)
        adapter.projects = PrivateDict({key: entry})
        adapter._pairs = PrivateDict({key: pair})
        adapter.service = BuiltinGitLabDeliveryService(
            gitlab_base_url=adapter.base, transport_policy=adapter.policy,
            controlled_http_origin=adapter.base if adapter.policy == registry.HTTP else None,
            credential_provider=adapter.secret, ca_pem=connection.ca_bundle_pem, managed=True,
            projects={key: entry["path"]}, targets={key: branch}, project_ids={key: entry["id"]},
        )
        adapter.http = adapter.service._http
        return adapter

    def inspect_remote(self, key, ref, paths):
        from ..api.control import ensure_public

        root = self.project_root(key)
        project = self.get(key, root)
        require(project["id"] == self.projects[key]["id"]
                and project["path_with_namespace"] == self.projects[key]["path"]
                and project["archived"] is False)
        rules = self.get(key, root + "/protected_branches?per_page=100", True)
        require(isinstance(rules, list) and len(rules) <= 100)
        branches = []
        head = None
        for rule in rules:
            name = rule["name"]
            if "*" in name or "?" in name or "[" in name:
                continue
            ensure_public(name, self._pairs[key].values())
            registry.branch(name)
            detail = self.get(key, root + "/repository/branches/" + quote(name, safe=""),
                              inspect_ref=name)
            require(detail["name"] == name and type(detail["can_push"]) is bool
                    and type(rule["allow_force_push"]) is bool)
            if name == ref:
                head = detail.get("commit", {}).get("id")
            branches.append(dict(name=name, allow_force_push=rule["allow_force_push"],
                                 bot_can_push=detail["can_push"],
                                 compliant=protected_target(detail, rules, name)))
        files = []
        if paths:
            require(any(b["name"] == ref for b in branches))
            if head is not None:
                require(re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", head))
            for path in paths:
                data = self.get(key, file_route(root, path, ref), inspect_ref=ref)
                files.append(dict(path=path, ref_commit=head, **data))
        return dict(inspected_at=datetime.now(UTC).isoformat(), remote_writes=0,
                    protected_branches=branches, reviewed_files=files)

    def diagnose(self, key, steps):
        current = 0
        completed = set()

        def mark(index):
            nonlocal current
            completed.add(current)
            current = index

        item = self.projects[key]
        try:
            self.service._bound()
            for actor in self.users:
                require(super().verify(key, actor, mark))
            mark(5)
            reviewed = {}
            for step in steps:
                if step.repo_key != key:
                    continue
                step.validate_argv()
                for path, expected in step.reviewed_files.items():
                    filename = path if step.cwd == "." else step.cwd + "/" + path
                    if filename not in reviewed:
                        route = file_route(self.project_root(key), filename, item["target_branch"])
                        reviewed[filename] = self.get(key, route)["sha256"]
                    require(reviewed[filename] == expected)
        except TransportViolation:
            raise
        except httpx.HTTPError:
            return diagnosis(key, item, 0)
        except Exception:
            return diagnosis(key, item, current, completed)
        return diagnosis(key, item)

    def check_checkout(self, project, run, data):
        snap = run.workspace_snapshot
        require(snap["binding"] == data["registry_binding"] == registry.binding(project))
        require(set(snap["heads"]) == set(self.projects))
        require(
            data["target_branches"] == {k: self.projects[k]["target_branch"] for k in data["keys"]}
        )
        require(snap["heads"] == {**data["heads"], **data["integration_heads"]})
        for key, head in snap["heads"].items():
            path = mirrors.linked(lab.root(), run.id, key, self.project)
            target = self.projects[key]["target_branch"]
            require(lab.git(path, "rev-parse", "refs/heads/" + target) == head)
        require(lab.matches(run.id, snap["heads"]))

    def matches(self, project):
        if project.id != self.project or project.org_id != self.org:
            return False
        repos = registry.registry(project)
        if (project.admission or {}).get("transport_policy", registry.HTTPS) != self.policy:
            raise TransportViolation("PROJECT_BINDING")
        if repos.keys() != self.projects.keys():
            return False
        for k, repo in repos.items():
            p = self.projects[k]
            if (
                repo.remote_origin != self.base
                or repo.transport != self.policy
                or repo.project_path != p["path"]
                or repo.gitlab_project_id != p["id"]
            ):
                raise TransportViolation("PROJECT_BINDING")
            if repo.default_target_branch != p["target_branch"]:
                self.invalid_target(k)
            if repo.repo_role != p["role"] or repo.workspace_kind != registry.REAL:
                return False
        return True

    def invalid_target(self, key):
        fail(
            422,
            "REPO_TARGET_BRANCH_INVALID",
            project_id=self.project,
            repo_key=key,
            target_branch=self.projects[key]["target_branch"],
            reason="UNVERIFIED_TARGET",
        )

    def secret(self, key):
        return "oauth2", self._pairs[key]["delivery"]

    def project_root(self, key):
        return f"projects/{self.projects[key]['id']}"

    def get(self, key, path, observer=False, *, inspect_ref=None):
        from .gitlab_transition import SELF, token_evidence

        if self.base != self.service._origin or key not in self.projects:
            raise TransportViolation("PROJECT_BINDING")
        root = self.project_root(key)
        project = self.projects[key]
        if (
            self.service.projects[key] != project["path"]
            or self.service.project_ids[key] != project["id"]
            or self.service.targets[key] != project["target_branch"]
        ):
            raise TransportViolation("PROJECT_BINDING")
        ref = registry.branch(inspect_ref) if inspect_ref is not None else project["target_branch"]
        target = root + "/repository/branches/" + quote(ref, safe="")
        prefix = root + "/repository/files/"
        raw = path.startswith(prefix)
        if raw:
            filename = unquote(path[len(prefix):].split("/", 1)[0])
            try:
                relative(filename)
            except ValueError:
                raise TransportViolation("PROJECT_PATH") from None
            if observer or path != file_route(root, filename, ref):
                raise TransportViolation("PROJECT_PATH")
        rules = root + "/protected_branches?per_page=100"
        own = root + "/access_tokens/" + str(project.get("observer_id"))
        delivery = root + "/access_tokens/" + str(project.get("token_id"))
        if raw:
            routes = {path}
        elif getattr(self, "draft", False):
            routes = {rules} if observer else {target, root}
        elif observer:
            routes = {SELF, "user", rules, own, delivery, f"users/{project['bot']}"}
            routes.update(f"users/{uid}" for uid in self.users.values())
            routes.update(
                f"{root}/members/all/{uid}"
                for uid in (project["bot"], project["observer_bot"], *self.users.values())
            )
        else:
            routes = {SELF, "user", root, target}
        if path not in routes:
            raise TransportViolation("PROJECT_PATH")
        headers = PrivateDict(
            {"PRIVATE-TOKEN": self._pairs[key]["observer" if observer else "delivery"]}
        )
        response = self.service._read(self.base + "/api/v4/" + path, headers=headers, digest=raw)
        if response.status_code == 401 or response.status_code >= 500:
            raise httpx.HTTPError("GitLab unavailable")
        if raw:
            if response.status_code == 404:
                return dict(found=False, sha256=None, size_bytes=None)
            require(response.status_code == 200)
            return dict(found=True, sha256=response.extensions["sha256"],
                        size_bytes=response.extensions["size_bytes"])
        if path == target and response.status_code == 404:
            self.invalid_target(key)
        require(response.status_code == 200)
        data = checked_json(response)
        if path in (SELF, own, delivery):
            token_evidence(data, project, observer and path != delivery)
        elif path not in (rules, target):
            require(type(data["id"]) is int)
        return data

    def verify(self, key, user):
        try:
            return super().verify(key, user)
        except TransportViolation as exc:
            exc.detail["details"].update(project_id=self.project, repo_key=key)
            raise
        except HTTPException:
            raise
        except Exception:
            pass
        raise ValueError("unverified GitLab policy")

    def readable(self, key, user):
        if user not in self.users or key not in self.projects:
            return False
        try:
            uid = self.users[user]
            member = self.get(key, self.project_root(key) + f"/members/all/{uid}", True)
            return (
                member["id"] == uid
                and member["state"] == "active"
                and type(member["access_level"]) is int
                and member["access_level"] >= 20
                and not member.get("locked")
                and member.get("membership_state", "active") == "active"
                and (
                    not member.get("expires_at")
                    or date.fromisoformat(member["expires_at"]) > datetime.now(UTC).date()
                )
            )
        except HTTPException:
            raise
        except Exception:
            return False

    def seed(self, run, key, head):
        require(key in self.projects)

    def head(self, run, key, branch):
        return self.service.fetch_branch_head(self.projects[key]["path"], branch, repo_key=key)

    def history_count(self, run, key, expected, actual):
        if not actual:
            return 0
        return len(
            self.service.commit_history(self.projects[key]["path"], expected, actual, repo_key=key)
        )

    def request(self, run, row, branch):
        key = row.repo_key
        p = self.projects[key]
        require(p["role"] == "MODIFIABLE" and row.target_branch == p["target_branch"])
        require(re.fullmatch("orchestrail/" + run + "-[1-9][0-9]*", branch))
        return RepoDeliveryRequest(
            row.delivery_id,
            row.task_id,
            row.revision_id,
            key,
            str(mirrors.linked(lab.root(), run, key, self.project)),
            self.base + "/" + p["path"] + ".git",
            p["path"],
            branch,
            row.target_branch,
            row.tested_commit,
            "Orchestrail " + key,
            "Tested " + row.tested_commit + " previous " + (row.previous_mr_ref or ""),
            frozen_target_head=row.target_head,
        )

    def perform(self, req, kind, previous, *, user):
        p = self.projects[req.repo_key]
        require(self.write_enabled and kind in ("PUSH", "MR") and p["role"] == "MODIFIABLE")
        require(req.target_branch == p["target_branch"] and req.gitlab_project_path == p["path"])
        require(req.remote_url == self.base + "/" + p["path"] + ".git")
        match = re.fullmatch(r"orchestrail/([a-f0-9]{32})-[1-9][0-9]*", req.source_branch)
        require(match and req.source_branch != req.target_branch)
        path = mirrors.linked(lab.root(), match[1], req.repo_key, self.project)
        require(str(path) == req.worktree_path and user in self.users)
        require(self.verify(req.repo_key, user))
        require(
            req.frozen_target_head
            and self.head(match[1], req.repo_key, req.target_branch) == req.frozen_target_head
        )
        if kind == "PUSH":
            return self.service.push_branch(req)
        return self.service.upsert_mr(req, previous=previous)


class ProjectGitLab:
    """Publish whole routing tables. Retired clients live until their last reader exits."""

    def __init__(self, configs, demo=None, *, root=None, managed=False):
        from .vault import generation

        self._lock = RLock()
        self._refs = {}
        self._retired = set()
        self._snapshot = ContextVar("project_routes", default=None)
        self.root = Path(root) if root else None
        self.generation = generation(self.root) if self.root else 0
        self.configs = configs
        self.adapters = PrivateDict()
        self.demo = demo
        try:
            for key, config in configs.items():
                require(key == config["project_id"])
                self.adapters[key] = GenericGitLabAdapter(
                    config, managed=managed or self.generation > 0
                )
        except HTTPException:
            self.close()
            raise
        except Exception:
            self.close()
        else:
            return
        raise ValueError("invalid project bindings")

    @property
    def live(self):
        return self.demo is not None

    def prepare(self, run, key, user):
        require(self.demo is not None)
        return self.demo.prepare(run, key, user)

    def prepare_reload(self, configs):
        return ProjectGitLab(configs, managed=True)

    def _retire(self, adapters):
        for value in adapters.values():
            if self._refs.get(value):
                self._retired.add(value)
            else:
                value.http.close()

    def install(self, fresh, generation, scope=None):
        with self._lock:
            old = self.adapters
            self.adapters, fresh.adapters = fresh.adapters, PrivateDict()
            self.configs, self.generation = fresh.configs, generation
            if scope is not None:
                scope.configs = self.configs
            self._retire(old)

    def refresh(self, scope=None):
        from .vault import exclusive, generation, load_projects

        if not self.root:
            return
        if generation(self.root) != self.generation:
            with exclusive(self.root.parent):
                current = generation(self.root)
                if current != self.generation:
                    if (self.root.parent / "projects.pending").exists():
                        raise ValueError("pending private installation")
                    self.install(self.prepare_reload(load_projects(self.root)), current, scope)
        if scope is not None:
            with self._lock:
                scope.configs = self.configs

    def resolve(self, key):
        if key == "mall-core":
            return self.demo
        snapshot = self._snapshot.get()
        if snapshot is not None:
            return snapshot.get(key)
        self.refresh()
        with self._lock:
            return self.adapters.get(key)

    @contextmanager
    def lease(self, project_id):
        self.refresh()
        with self._lock:
            adapter = self.adapters[project_id]
            self._refs[adapter] = self._refs.get(adapter, 0) + 1
        try:
            yield adapter
        finally:
            self._release([adapter])

    def _release(self, values):
        with self._lock:
            for adapter in values:
                self._refs[adapter] -= 1
                if not self._refs[adapter]:
                    del self._refs[adapter]
                    if adapter in self._retired:
                        self._retired.remove(adapter)
                        adapter.http.close()

    @contextmanager
    def snapshot(self):
        # Existing delivery APIs resolve more than once and check object identity.
        # Pin the same adapters for the complete request or relay dispatch.
        with self._lock:
            routes = self.adapters
            for adapter in routes.values():
                self._refs[adapter] = self._refs.get(adapter, 0) + 1
        marker = self._snapshot.set(routes)
        try:
            yield
        finally:
            self._snapshot.reset(marker)
            self._release(routes.values())

    def close(self):
        with self._lock:
            self._retire(self.adapters)
            self.adapters = PrivateDict()
            if self.demo:
                self.demo.http.close()
                self.demo = None


def routing_snapshot(pilot):
    return pilot.snapshot() if isinstance(pilot, ProjectGitLab) else nullcontext()


def for_project(project, git):
    if isinstance(git, ProjectGitLab):
        git = git.resolve(project.id)
    if isinstance(git, GenericGitLabAdapter):
        return git if git.matches(project) else None
    return git if project.id == "mall-core" else None


def configured(sandbox):
    if sandbox or os.getenv("ORCHESTRAIL_EXECUTION") != "true":
        return None
    try:
        root = os.getenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR")
        demo = LiveGitLab() if os.getenv("ORCHESTRAIL_GITLAB_BASE_URL") else None
        if root:
            from .gitlab_transition import load_projects

            from .vault import exclusive

            with exclusive(Path(root).parent):
                if (Path(root).parent / "projects.pending").exists():
                    raise ValueError("installation pending")
                return ProjectGitLab(load_projects(root), demo, root=root)
        return demo
    except Exception:
        return None


def enabled(project):
    return (
        project is not None
        and isinstance(project.admission, dict)
        and project.admission.get("real_delivery_allowed") is True
    )


def mapped(db, project, actor, git):
    from .gitlab_transition import named_actor
    from ..persistence.models import UserRow

    if not enabled(project) or not git or actor not in getattr(git, "users", {}):
        return False
    if isinstance(git, GenericGitLabAdapter):
        user = db.get(UserRow, actor)
        return (
            git.write_enabled
            and user is not None
            and user.org_id == project.org_id
            and bool(user.oidc_issuer)
            and named_actor(user.oidc_subject)
            and named_actor(actor)
        )
    return isinstance(git, LiveGitLab) and project.id == "mall-core"


def allowed(project, user, git, keys):
    """No cached authority. Evaluate only the logged-in human and the bound repositories."""
    if not enabled(project) or not keys:
        return False
    try:
        git = for_project(project, git)
        if isinstance(git, GenericGitLabAdapter):
            if not git.write_enabled or not set(keys) <= {
                k for k, r in registry.registry(project).items() if r.modifiable
            }:
                return False
            keys = git.projects
        elif not isinstance(git, LiveGitLab):
            return False
        return all(git.verify(key, user) is True for key in sorted(keys))
    except HTTPException:
        raise
    except Exception:
        return False


def require_delivery(w, keys, *, submitting=False):
    from ..api.local_gitlab import LocalGitLab

    backend = w.request.app.state.pilot if hasattr(w, "request") else w.db.info.get("pilot")
    git = for_project(w.project, backend)
    admission = w.project.admission or {}
    if (
        w.project.id == "mall-core"
        and isinstance(admission, dict)
        and "real_delivery_allowed" not in admission
        and (
            type(git) is LocalGitLab or (submitting and git is None and w.request.app.state.sandbox)
        )
    ):
        return
    if (
        backend is not w.db.info.get("pilot")
        or not mapped(w.db, w.project, w.actor["id"], git)
        or not allowed(w.project, w.actor["id"], git, keys)
    ):
        fail(
            422,
            "REAL_DELIVERY_NOT_ENABLED",
            project_id=w.project.id,
            missing_items=["gitlab_policy" if enabled(w.project) else "real_delivery_allowed"],
        )


def stage_plan(db, task, project, run, revision):
    """Only the control plane opens the private transport, before handing off PLAN."""
    from ..delivery.builtin_gitlab import reject_proxy

    reject_proxy()
    backend = db.info.get("pilot")
    git = for_project(project, backend)
    if run.workspace_snapshot.get("binding") != registry.binding(project):
        fail(409, "APPROVAL_BINDING_INVALIDATED")
    if not isinstance(git, GenericGitLabAdapter):
        if (run.dispatch_mode == "TEMPORAL" or isinstance(backend, ProjectGitLab)
                or os.getenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR")):
            raise TransportViolation("PROJECT_BINDING")
        return
    actor = task.owner_user_id
    if actor not in git.users or (
        revision.delivery_mode == "REAL" and not mapped(db, project, actor, git)
    ):
        fail(422, "REAL_DELIVERY_NOT_ENABLED", missing_items=["gitlab_policy"])
    temporal = run.dispatch_mode == "TEMPORAL"
    published = temporal and "staged" in run.workspace_snapshot
    pending = {}
    if temporal:
        from ..workspace import staging

        try:
            if published:
                staging.verify(task, project, run)
            else:
                pending = staging.pending(task, project, run)
        except Exception:
            fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")
    heads = {}
    for key in git.projects:
        try:
            require(git.verify(key, actor) is True)
            if temporal:
                heads[key] = git.head(run.id, key, git.projects[key]["target_branch"])
                require(heads[key])
        except HTTPException:
            raise
        except Exception:
            fail(
                503,
                "REAL_REPO_MIRROR_UNAVAILABLE",
                project_id=project.id,
                repo_key=key,
                node_id=run.node_id,
                reason="UNVERIFIED_POLICY",
            )
    if published:
        if heads != run.workspace_snapshot["heads"]:
            fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")
        return
    for key in git.projects:
        try:
            path = mirrors.prepare(
                lab.root(), project, run.id, key, fetch_branch=git.service.fetch_branch,
                refresh=temporal, pending_head=pending.get(key), expected_head=heads.get(key),
            )
            if temporal:
                pending = {**pending, key: heads[key]}
                staging.remember(task, project, run, pending)
                target = git.projects[key]["target_branch"]
                require(lab.git(path, "rev-parse", "HEAD") == heads[key]
                        == lab.git(path, "rev-parse", "refs/heads/" + target)
                        == git.head(run.id, key, target))
        except TransportViolation:
            raise
        except HTTPException:
            raise
        except Exception:
            fail(
                503,
                "REAL_REPO_MIRROR_UNAVAILABLE",
                project_id=project.id,
                repo_key=key,
                node_id=run.node_id,
                reason="CHECKOUT",
            )
    if temporal:
        try:
            staging.seal(task, project, run, heads)
        except Exception:
            fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="INVALID_HANDOFF")
