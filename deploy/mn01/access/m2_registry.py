"""Closed-window project registration. No remote calls, migration or implicit repair."""

import hashlib
import json
import time
import os
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import delete, select, update

import injection
from injection import require
from m1_files import write
from orchestrail_v2.ai.drivers.live import unique
from orchestrail_v2.ai.redaction import contains_credentials
from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.infra.gitlab import GenericGitLabAdapter
from orchestrail_v2.infra.gitlab_transition import named_actor
from orchestrail_v2.persistence import models as m
from orchestrail_v2.runner.profile import profile
from orchestrail_v2.workspace import registry as reg

ROLES = ("DEVELOPER", "INDEPENDENT_SECURITY")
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
    from m1_project import TOOLS, validate as single

    require(config.get("real_delivery_allowed", False) is False)
    if len(config["repos"]) == 1:
        single(config)
    else:
        require(config.get("transport_policy", reg.HTTPS) == reg.HTTPS)
        require(named_actor(config["org_id"]) and named_actor(config["project_id"]))
        require(config["project_id"].casefold() != "mall-core")
        for row in config["repos"]:
            require(
                named_actor(row["repo_key"])
                and row["repo_key"].casefold()
                not in {"order-api", "shop-web", "mall-gateway"}
            )
            require(not row["project_path"].casefold().startswith("mall-core/"))
    git = GenericGitLabAdapter(config)
    with git.http:
        record = definition(config, git)
        require(not git.write_enabled and len(git.users) == 1)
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
    require(configs)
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
        role=ask("项目角色 "),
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


def reconcile(db, root, project, action, security):
    """Check builds only transient definitions. Re-running register never restores a withdrawal."""
    require(action in {"check", "register", "withdraw"})
    with db.no_autoflush:
        config = checked(root)[reg.identifier(project)]
        expected = validate(config)
        actors = principals(root / "private")
        (owner,) = config["users"]
        rows = [actors[owner], actors[security]]
        require(tuple(row["role"] for row in rows) == ROLES)
        require(all(row["org"] == expected.org_id for row in rows))
        required = {(row["actor"], row["role"]) for row in rows}
        existing = db.get(m.ProjectRow, project)
        members = assigned(db, project)
        if existing:
            require(same(existing, expected))
        absent = [row for row in rows if not verify_user(db, row)]
        if action == "check":
            return bool(
                existing
                and existing.readiness_status == "READY"
                and members == required
                and not absent
            )
        if action == "withdraw":
            require(existing and members <= required and not absent)
            existing.readiness_status = "REVOKED"
            db.execute(delete(m.ProjectRoleRow).filter_by(project_id=project))
            db.execute(
                update(m.SessionRow)
                .where(
                    m.SessionRow.user_id.in_((owner, security)),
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
            require(
                existing.readiness_status == "READY"
                and members == required
                and not absent
            )
        else:
            require(not members)
            for row in absent:
                db.add(
                    m.UserRow(
                        id=row["actor"],
                        org_id=row["org"],
                        oidc_issuer=row["issuer"],
                        oidc_subject=row["subject"],
                        name=row["actor"],
                        dept="项目",
                        email=row["actor"] + "@example.invalid",
                    )
                )
            db.add(expected)
            db.flush()
            db.add_all(
                m.ProjectRoleRow(user_id=uid, role=role, project_id=project)
                for uid, role in required
            )
        db.flush()
        return True
