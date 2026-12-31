"""Closed-window project registration. No remote calls, migration or implicit repair."""

import hashlib
import json
import time
import os
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import delete, select, text, update

import injection
from injection import require
from m1_files import write
from orchestrail_v2.ai.drivers.live import unique
from orchestrail_v2.ai.redaction import contains_credentials
from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.infra.gitlab import GenericGitLabAdapter
from orchestrail_v2.infra.gitlab_transition import named_actor
from orchestrail_v2.persistence import models as m
from orchestrail_v2.runner.profile import TOOLS, profile
from orchestrail_v2.workspace import registry as reg

ROLES = ("DEVELOPER", "INDEPENDENT_SECURITY", "PLATFORM_ADMIN")
# ProjectRoleRow has a project FK. This installation-local row cannot be a
# repository ID, cannot be scheduled and is outside both SQL functions.
IDENTITIES = "_m2_principals"
COLUMNS = (
    "id",
    "org_id",
    "name",
    "policy_version",
    "repos_json",
    "checks_json",
    "admission",
)


def definition(config, git):
    admission = dict(config["admission"])
    require(
        set(admission)
        <= {
            "preview_mode",
            "command_profile",
            "read_allowed",
            "write",
            "deliver",
            "accept",
            "preview",
            "report",
        }
    )
    admission.update(transport_policy=git.policy, real_delivery_allowed=False)
    if git.policy == reg.HTTP:
        admission["controlled_http_origin"] = git.base
    record = m.ProjectRow(
        id=git.project,
        org_id=git.org,
        name=config["name"],
        policy_version=reg.identifier(config["policy_version"]),
        checks_json="[]",
        admission=admission,
        readiness_status="READY",
    )
    record.register_repositories(
        [
            dict(
                repo_key=r["repo_key"],
                display_name=r.get("display_name", r["repo_key"]),
                remote_origin=git.base,
                project_path=r["project_path"],
                gitlab_project_id=r["gitlab_project_id"],
                default_target_branch=r["target_branch"],
                node_selector=r["node_selector"],
                repo_role=r.get("repo_role", "MODIFIABLE"),
                workspace_kind=reg.REAL,
                baseline=r.get("baseline"),
            )
            for r in config["repos"]
        ]
    )
    require(git.matches(record) and profile(record))
    for action in ("write", "deliver", "accept"):
        rights = admission.get(action, {})
        require(rights.keys() <= git.users.keys())
        for keys in rights.values():
            require(
                isinstance(keys, list)
                and len(keys) == len(set(keys))
                and all(record.repositories[k].modifiable for k in keys)
            )
    return record


def validate(config):
    from m1_project import ORIGIN, PROJECT, validate as single

    require(config.get("real_delivery_allowed", False) is False)
    policy = config.get("transport_policy", reg.HTTPS)
    if (policy == reg.HTTP and config["origin"] == ORIGIN
            and len(config["repos"]) == len(config["users"]) == 1
            and config["repos"][0]["project_path"] == PROJECT):
        # The offline M-1 registration retains its signed single-repo pin.
        limits = reg.intranet_origins()
        require(not limits or ORIGIN in limits)
        single(config)
    else:
        require(reg.web_origin(config["origin"], policy, True))
    require(named_actor(config["org_id"]) and named_actor(config["project_id"]))
    require(config["project_id"].casefold() != "mall-core")
    require(0 < len(config["repos"]) <= 16 and config["users"])
    require(config["name"].isprintable() and config["name"].strip()
            and len(config["name"]) <= 128 and not contains_credentials(config["name"]))
    for actor in config["users"]:
        reg.identifier(actor)
    for row in config["repos"]:
        require(named_actor(row["repo_key"])
                and row["repo_key"].casefold() not in {"order-api", "shop-web", "mall-gateway"})
        require(not row["project_path"].casefold().startswith("mall-core/"))
        require(set(row) <= {"repo_key", "project_path", "gitlab_project_id", "target_branch",
                             "node_selector", "baseline", "repo_role", "display_name",
                             "bot_user_id", "delivery_token_id", "observer_bot_id", "observer_token_id"})
    git = GenericGitLabAdapter(config)
    with git.http:
        record = definition(config, git)
        require(not git.write_enabled and git.users)
        require(record.admission["read_allowed"] is True)
        require(record.admission["report"] is True)
        require(type(record.admission["preview"]) is bool)
        require(reg.preview_mode(record) == reg.HEADLESS or record.admission["preview"])
        for step in profile(record).steps:
            require(step.argv[0] in TOOLS and step.reviewed_files)
        return record


def checked(root):
    from m1_project import installed

    configs = installed(root / "private/infra/projects")
    for config in configs.values():
        validate(config)
    return configs


def principals(private, extra=None):
    """One device, one subject, one organization and role. Never alias a demo key."""
    from device import registered
    from service import ISSUER

    folder = private / "infra/principals"
    data = []
    if os.path.lexists(folder):
        for name in sorted(injection.names(folder)):
            item = json.loads(injection.read(folder / name), object_pairs_hook=unique)
            require(name == reg.identifier(item["actor"]) + ".json")
            data.append(item)
    if extra is not None:
        data.append(extra)
    result = PrivateDict()
    if data:
        reserved = {
            injection.private_bytes(private / "device.pub"),
            *registered(private),
        }
        subjects = set()
        for row in data:
            require(set(row) == {"issuer", "subject", "actor", "org", "role", "point"})
            require(row["issuer"] == ISSUER and row["role"] in ROLES)
            for field in ("actor", "org", "subject"):
                require(
                    named_actor(row[field]) and not contains_credentials(row[field])
                )
            actor = reg.identifier(row["actor"])
            reg.identifier(row["org"])
            point = bytes.fromhex(row["point"])
            require(len(point) == 65 and point[0] == 4 and point not in reserved)
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
            require(
                actor.casefold() not in {k.casefold() for k in result}
                and row["subject"] not in subjects
            )
            reserved.add(point)
            subjects.add(row["subject"])
            result[actor] = PrivateDict(row)
    return result


def bind(private, ask):
    row = PrivateDict(
        issuer=ask("核准签发方 "),
        subject=ask("独立正式主体 "),
        actor=ask("平台用户 "),
        org=ask("组织 "),
        role=ask("唯一角色（PLATFORM_ADMIN / DEVELOPER / INDEPENDENT_SECURITY） "),
        point=ask("独立 P-256 设备公钥（未压缩十六进制） "),
    )
    principals(private, row)
    require(ask("确认独立设备和本人预绑定，输入 BIND ") == "BIND")
    folder = private / "infra/principals"
    folder.mkdir(mode=0o700, exist_ok=True)
    write(folder / (row["actor"] + ".json"), json.dumps(row).encode())
    return True


def approve(private, ask):
    """The independent authenticator signs the local request. No fallback to device.se."""
    path = private / "request"
    request = injection.private_bytes(path)
    require(len(request) == 43 and 0 <= time.time() - path.stat().st_mtime < 180)
    row = principals(private)[ask("独立平台身份 ")]
    require(ask("核对本次登录码 ") == hashlib.sha256(request).hexdigest()[:12].upper())
    proof = bytes.fromhex(ask("本人独立设备的本次签名（DER 十六进制） "))
    key = ec.EllipticCurvePublicKey.from_encoded_point(
        ec.SECP256R1(), bytes.fromhex(row["point"])
    )
    key.verify(proof, request, ec.ECDSA(hashes.SHA256()))
    require(
        injection.private_bytes(path) == request
        and 0 <= time.time() - path.stat().st_mtime < 180
    )
    write(private / "approval", proof)
    return True


def same(record, expected):
    return all(
        json.dumps(getattr(record, k), sort_keys=True)
        == json.dumps(getattr(expected, k), sort_keys=True)
        for k in COLUMNS
    )


def assigned(db, project):
    return set(
        db.execute(
            select(m.ProjectRoleRow.user_id, m.ProjectRoleRow.role).filter_by(
                project_id=project
            )
        )
    )


def verify_user(db, row):
    uid = row["actor"]
    user = db.get(m.UserRow, uid)
    other = db.scalar(
        select(m.UserRow.id).filter_by(
            oidc_issuer=row["issuer"], oidc_subject=row["subject"]
        )
    )
    require(other in (None, uid))
    if user:
        require(user.org_id == row["org"] and other == uid)
        for role, org in db.execute(
            select(m.ProjectRoleRow.role, m.ProjectRow.org_id)
            .join(m.ProjectRow)
            .where(m.ProjectRoleRow.user_id == uid)
        ):
            require(role == row["role"] and org == row["org"])
    return user


def add_user(db, row):
    db.add(m.UserRow(
        id=row["actor"], org_id=row["org"], oidc_issuer=row["issuer"],
        oidc_subject=row["subject"], name=row["actor"], dept="项目",
        email=row["actor"] + "@example.invalid",
    ))


def provision_identities(db, private, org):
    """Offline only. An empty deployment has no business project to hold roles."""
    actors = principals(private)
    require(actors and all(row["org"] == org for row in actors.values()))
    if os.path.lexists(private / "infra/m2"):
        injection.isolated(private.parent, "control", org=org)
    anchor = db.get(m.ProjectRow, IDENTITIES)
    if anchor:
        require(anchor.org_id == org and anchor.readiness_status == "IDENTITY_ONLY"
                and anchor.repos_json == "[]" and not anchor.admission)
    else:
        db.add(m.ProjectRow(id=IDENTITIES, org_id=org, name="独立身份预绑定",
                            readiness_status="IDENTITY_ONLY", policy_version="m2"))
    for row in actors.values():
        if not verify_user(db, row):
            add_user(db, row)
    db.flush()
    existing = assigned(db, IDENTITIES)
    required = {(uid, row["role"]) for uid, row in actors.items()}
    require(existing <= required)
    for uid, role in required - existing:
        db.add(m.ProjectRoleRow(user_id=uid, project_id=IDENTITIES, role=role))
    db.flush()
    return True


class Memberships:
    """Restricted PG adapter. Neither the API nor the relay can write role rows."""
    anchor = IDENTITIES

    def __init__(self, scope):
        self.scope = scope

    def sync(self, db, row, members):
        from orchestrail_v2.api import control
        from orchestrail_v2.api.errors import fail

        require(self.scope.running() and self.scope.org == row.org_id)
        if members:
            require({r.node_selector for r in row.repositories.values()} == {self.scope.node})
        directory = principals(self.scope.root / "private")
        desired = {(v["actor_id"], v["project_role"]) for v in members}
        for uid, role in desired:
            actor = directory.get(uid)
            if not (actor and actor["org"] == row.org_id and actor["role"] == role
                    and verify_user(db, actor)):
                fail(422, missing_items=["member_bindings"])
        db.flush()
        current = assigned(db, row.id)
        if current - desired or not members:
            db.execute(text("SELECT public.revoke_onboarded_project_roles(:project)"),
                       {"project": row.id})
            current = set()
        for uid, role in sorted(desired - current):
            db.execute(text("SELECT public.grant_onboarded_project_role(:project, :uid, :role)"),
                       dict(project=row.id, uid=uid, role=role))
        require(assigned(db, row.id) == desired)
        if not members:
            # Reuse the material-access revocation after the restricted deletion.
            control.sync_members(db, row, [])


def reconcile(db, root, project, action, security):
    """Check builds only transient definitions. Re-running register never restores a withdrawal."""
    require(action in {"check", "register", "withdraw"})
    with db.no_autoflush:
        config = checked(root)[reg.identifier(project)]
        expected = validate(config)
        actors = principals(root / "private")
        if isinstance(security, str):
            security = [security] if security else []
        require(len(set(security)) == len(security))
        required = {(uid, "DEVELOPER") for uid in config["users"]}
        required.update((uid, "INDEPENDENT_SECURITY") for uid in security)
        rows = [actors[uid] for uid, _ in required]
        require(all(actors[uid]["role"] == role for uid, role in required))
        require(all(row["org"] == expected.org_id for row in rows))
        existing = db.get(m.ProjectRow, project)
        members = assigned(db, project)
        if existing:
            require(same(existing, expected))
            if existing.onboarding:
                status = existing.onboarding["onboarding_status"]
                require(existing.readiness_status == {
                    "DRAFT": "PENDING_VERIFY", "VERIFIED": "PENDING_VERIFY",
                    "ACTIVE_SIMULATION": "READY", "DISABLED": "DISABLED",
                }[status])
                require(required == {(item["actor_id"], item["project_role"])
                                     for item in existing.onboarding["member_bindings"]})
        absent = [row for row in rows if not verify_user(db, row)]
        matches = bool(existing and (existing.onboarding or existing.readiness_status == "READY")
                       and members == required and not absent)
        if action == "check":
            return matches
        if action == "withdraw":
            require(existing and members <= required and not absent)
            existing.readiness_status = "REVOKED"
            db.execute(delete(m.ProjectRoleRow).filter_by(project_id=project))
            db.execute(
                update(m.SessionRow)
                .where(
                    m.SessionRow.user_id.in_([r["actor"] for r in rows]),
                    m.SessionRow.revoked_at.is_(None),
                )
                .values(revoked_at=m.utcnow())
            )
            db.execute(
                update(m.UserAccessRow)
                .where(
                    m.UserAccessRow.task_id.in_(
                        select(m.TaskRow.id).filter_by(project_id=project)
                    )
                )
                .values(revoked=True)
            )
        elif existing:
            require(matches)
        else:
            require(not members)
            for row in absent:
                add_user(db, row)
            db.add(expected)
            db.flush()
            db.add_all(
                m.ProjectRoleRow(user_id=uid, role=role, project_id=project)
                for uid, role in required
            )
        db.flush()
        return True
