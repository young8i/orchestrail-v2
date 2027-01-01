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


def _read_private_bytes(path, limit):
    check_private(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as handle:
        check_private(path, descriptor=handle.fileno())
        data = handle.read(limit + 1)
    require(0 < len(data) <= limit)
    return data


def _read_private(path, limit=65536):
    return _read_private_bytes(path, limit).decode().strip()


def read_ca_bundle(path):
    """Preserve the installed PEM verbatim when staging a new project directory."""
    return _read_private_bytes(Path(path), 32768).decode()


def _load_project(folder):
    check_private(folder, directory=True)
    key = registry.identifier(folder.name)
    data = json.loads(_read_private(folder / "project.json", 256 * 1024), object_pairs_hook=unique)
    require(isinstance(data, dict) and data["project_id"] == key and key.casefold() != "mall-core")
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
            pairs[repo][role] = _read_private(child(folder, slot), 128 * 1024)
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
        return projects
    except Exception:
        pass
    raise ValueError("invalid private project installation")


# The web path builds the same private installation as the offline authoring tool.
# Only explicit public fields are projected into the repository registry.
BINDING_IDS = ("bot_user_id", "observer_bot_id", "delivery_token_id", "observer_token_id")
RIGHTS = ("write", "deliver", "accept")


def managed_values(configs):
    for config in configs.values():
        for pair in config["credentials"].values():
            yield from pair.values()


def reject_reuse(project, kind):
    from ..api.errors import fail

    fail(422, "CREDENTIAL_REUSE_FORBIDDEN", project_id=project, conflict_kind=kind)


def validate_uniqueness(configs, project, origin, repos, pairs, people):
    from ..api.errors import fail

    previous = set(managed_values(configs))
    for pair in pairs.values():
        for material in pair.values():
            if material in previous:
                reject_reuse(project, "BOT_BINDING")
            previous.add(material)

    occupied, bots, records = set(), set(people), set()
    for key, config in configs.items():
        if key == project or config["origin"] != origin:
            continue
        for item in config["repos"]:
            occupied.update((item["project_path"].casefold(), item["gitlab_project_id"]))
            bots.update((item["bot_user_id"], item["observer_bot_id"]))
            records.update((item["delivery_token_id"], item["observer_token_id"]))
    for item in repos:
        remote = {item["project_path"].casefold(), item["gitlab_project_id"]}
        if occupied & remote:
            fail(409, "PROJECT_ID_ALREADY_EXISTS", project_id=project, conflict_kind="REMOTE")
        occupied.update(remote)
        for name in BINDING_IDS:
            seen = records if name.endswith("token_id") else bots
            if item[name] in seen:
                reject_reuse(project, "RECORD_ID")
            seen.add(item[name])


def validate_members(members, repos):
    editable = {r["repo_key"] for r in repos if r["repo_role"] == "MODIFIABLE"}
    require(editable)
    actors = set()
    people = PrivateDict()
    rights = {name: {} for name in RIGHTS}
    for member in members:
        actor = member["actor_id"]
        require(named_actor(actor) and actor.casefold() not in actors)
        actors.add(actor.casefold())
        developer = member["project_role"] == "DEVELOPER"
        if developer:
            require(member["gitlab_user_id"] and member["gitlab_user_id"] not in people.values())
            people[actor] = member["gitlab_user_id"]
        for action in RIGHTS:
            keys = member["rights"][action + "_repos"]
            require(len(keys) == len(set(keys)) and set(keys) <= editable)
            if developer:
                rights[action][actor] = keys
            else:
                require(not keys)
    require(people)
    return people, rights


def verification_changed(prior, new, old, meta):
    if old["member_bindings"] != meta["member_bindings"]:
        return True
    if any(prior.get(k) != new.get(k) for k in ("origin", "transport_policy", "policy_version",
                                              "repos", "admission")):
        return True
    pem = read_ca_bundle(prior["ca_bundle"]).strip() if prior.get("ca_bundle") else ""
    return pem != (new.get("ca_bundle_pem") or "").strip()


def configure_project(row, configs, fields, submitted, rotations, now):
    """Validate the complete candidate in memory before creating any staged file."""
    from ..delivery.builtin_gitlab import validate_web_origin
    from ..runner.profile import TOOLS, profile

    prior = configs.get(row.id, {})
    meta = dict(row.onboarding or {})
    origin = fields.get("origin", prior.get("origin"))
    policy = fields.get("transport_policy", prior.get("transport_policy", registry.HTTPS))
    pem = fields.get("ca_bundle_pem")
    if "ca_bundle_pem" not in fields and prior.get("ca_bundle"):
        pem = read_ca_bundle(prior["ca_bundle"])
    confirmation = fields.get("confirm_intranet_http_risk",
                              bool(prior and not {"origin", "transport_policy"} & fields.keys()))
    validate_web_origin(origin, policy, confirmation, pem)
    require(named_actor(registry.identifier(row.id)))
    row.name = fields.get("name", row.name)
    require(row.name.isprintable() and row.name.strip())
    row.policy_version = registry.identifier(fields.get("policy_version", row.policy_version))
    old = {r["repo_key"]: r for r in prior.get("repos", [])}
    repos = [dict(r) for r in fields.get("repos", list(old.values()))]
    registered = row.repositories if prior else {}
    pairs = PrivateDict()
    rotated = dict(meta.get("rotated", {}))
    require(set(rotations) <= old.keys())
    for record in repos:
        key = registry.identifier(record["repo_key"])
        require(key not in pairs and key.casefold() not in {"order-api", "shop-web", "mall-gateway"})
        require(named_actor(key) and not record["project_path"].casefold().startswith("mall-core/"))
        if prior:
            require(key in old)
            record.setdefault("repo_role", registered[key].repo_role)
            record.setdefault("display_name", registered[key].display_name)
            record.setdefault("node_selector", registered[key].node_selector)
            for name in BINDING_IDS:
                require(record.get(name) in (None, old[key][name]))
                record[name] = rotations.get(key, old[key])[name]
        if key in submitted:
            pairs[key] = submitted[key]
            rotated[key] = now
        else:
            pairs[key] = prior["credentials"][key]
    members = fields.get("member_bindings", meta.get("member_bindings"))
    people, rights = validate_members(members, repos)
    validate_uniqueness(configs, row.id, origin, repos, submitted, people.values())
    admission = dict(prior.get("admission", {}))
    admission.update(fields.get("admission_flags", {}))
    admission.update({k: fields[k] for k in ("command_profile", "preview_mode") if k in fields})
    admission.update(rights)
    require(admission["preview_mode"] != registry.MANAGED or admission["preview"] is True)
    row.admission = dict(admission, real_delivery_allowed=False, transport_policy=policy)
    if policy == registry.HTTP:
        row.admission["controlled_http_origin"] = origin
    row.register_repositories([
        dict(repo_key=r["repo_key"], display_name=r["display_name"], remote_origin=origin,
             project_path=r["project_path"], gitlab_project_id=r["gitlab_project_id"],
             default_target_branch=r["target_branch"], node_selector=r["node_selector"],
             repo_role=r["repo_role"], workspace_kind=registry.REAL, baseline=r.get("baseline"))
        for r in repos
    ])
    for step in profile(row).steps:
        require(step.argv[0] in TOOLS and step.reviewed_files)
        require(all("%" not in path for path in step.reviewed_files))
    for r in repos:
        pair = pairs[r["repo_key"]]
        check_binding(people, r["bot_user_id"], r["delivery_token_id"], r["observer_bot_id"],
                      r["observer_token_id"], pair["delivery"], pair["observer"])
    row.onboarding = dict(meta, member_bindings=members, rotated=rotated,
                          ca_bundle_configured=bool(pem),
                          bindings={r["repo_key"]: {k: r[k] for k in BINDING_IDS} for r in repos})
    return PrivateDict(
        project_id=row.id, org_id=row.org_id, name=row.name, policy_version=row.policy_version,
        repos=repos, users=people, credentials=pairs, admission=admission, origin=origin,
        real_delivery_allowed=False, transport_policy=policy, ca_bundle_pem=pem,
    )
