"""Offline project enrollment, reconciliation and local withdrawal for one repository."""

import json
import os
from pathlib import Path
import tempfile

from injection import directory, require
from m1_files import activate, exclusive, read, sync, write
from orchestrail_v2.ai.redaction import contains_credentials
from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.infra.gitlab import GenericGitLabAdapter
from orchestrail_v2.infra.gitlab_transition import (
    ORIGIN,
    PROJECT,
    load_projects,
    named_actor,
)
from orchestrail_v2.persistence.models import ProjectRow
from orchestrail_v2.runner.profile import MAXIMUM, profile
from orchestrail_v2.workspace import registry as reg

BOT_FIELDS = (
    "bot_user_id",
    "delivery_token_id",
    "observer_bot_id",
    "observer_token_id",
)
RIGHTS = ("write", "deliver", "accept")
TOOLS = {
    "python",
    "python3",
    "python3.12",
    "node",
    "npm",
    "yarn",
    "pnpm",
    "make",
    "go",
    "cargo",
    "gradle",
    "mvn",
    "maven",
    "pytest",
    "ruby",
    "java",
}


def number(value):
    require(value.isascii() and value.isdecimal() and not value.startswith("0"))
    return int(value)


def collect_profile(key, ask):
    version = ask("受审命令版本 ")
    mode = ask("预览模式（空为 HEADLESS_CHECKS_ONLY） ") or reg.HEADLESS
    steps = []
    for slot, maximum in MAXIMUM.items():
        if slot.startswith("preview_") and mode != reg.MANAGED:
            continue
        exe = ask(slot + " 工具名（可选槽可留空） ")
        if not exe:
            continue
        argv = [exe]
        while item := ask("单个参数（空结束） "):
            require(len(argv) < 64)
            argv.append(item)
        cwd = ask("工作目录（空为当前目录） ") or "."
        timeout = ask("超时秒数（空为槽上限） ")
        files = {}
        while path := ask("已审核文件相对路径（空结束） "):
            require(path not in files)
            files[path] = ask("已审核文件 SHA256 ")
        steps.append(
            dict(
                repo_key=key,
                slot=slot,
                argv=argv,
                cwd=cwd,
                timeout_seconds=number(timeout) if timeout else maximum,
                reviewed_files=files,
            )
        )
    return dict(
        preview_mode=mode, command_profile=dict(profile_version=version, steps=steps)
    )


def identity(ask):
    return dict(
        zip(
            BOT_FIELDS,
            (
                number(ask("交付机器人 ID ")),
                number(ask("交付令牌记录 ID ")),
                number(ask("观察机器人 ID ")),
                number(ask("观察令牌记录 ID ")),
            ),
            strict=True,
        )
    )


def collect(project, ask):
    data = PrivateDict(
        project_id=project,
        org_id=ask("组织 ID "),
        name=ask("项目名 "),
        policy_version=ask("策略版本 "),
        real_delivery_allowed=False,
    )
    data["transport_policy"] = ask("传输策略（空为 HTTPS_STRICT） ") or reg.HTTPS
    data["origin"] = ask("批准的精确原点 ")
    key = ask("仓键 ")
    repo = dict(
        repo_key=key,
        project_path=ask("项目路径 "),
        gitlab_project_id=number(ask("GitLab 项目 ID ")),
        target_branch=ask("受保护目标分支 "),
        node_selector=ask("节点 ID "),
    )
    if baseline := ask("已授权基线（可空） "):
        repo["baseline"] = baseline
    data["repos"] = [repo]
    actor = ask("本人平台 ID ")
    data["users"] = PrivateDict({actor: number(ask("本人 GitLab ID "))})
    repo.update(identity(ask))
    admission = data["admission"] = collect_profile(key, ask)
    for right in ("read_allowed", "preview", "report", *RIGHTS):
        answer = ask(right + " 授权 YES 或 NO ")
        require(answer in ("YES", "NO"))
        allowed = answer == "YES"
        admission[right] = (
            ({actor: [key]} if allowed else {}) if right in RIGHTS else allowed
        )
    ca = None
    if data["transport_policy"] == reg.HTTPS:
        lines = []
        while line := ask("公共 CA PEM 逐行输入（空结束，默认系统信任） "):
            lines.append(line)
        if lines:
            ca = ("\n".join(lines) + "\n").encode()
    return data, ca


def pin(data):
    require(len(data["repos"]) == len(data["users"]) == 1)
    repo = data["repos"][0]
    policy = data.get("transport_policy", reg.HTTPS)
    origin, path = data["origin"], repo["project_path"]
    if policy == reg.HTTP or path.casefold() == PROJECT.casefold() or origin == ORIGIN:
        require((policy, origin, path) == (reg.HTTP, ORIGIN, PROJECT))
    else:
        require(
            policy == reg.HTTPS
            and origin.startswith("https://")
            and reg.origin_allowed(origin, None)
        )
    return repo


def authorize(data, ask, *, network=False):
    repo = pin(data)
    require(
        (ask("复核传输策略（空为 HTTPS_STRICT） ") or reg.HTTPS)
        == data.get("transport_policy", reg.HTTPS)
    )
    require(
        ask("核准完整原点及项目路径 ") == data["origin"] + "/" + repo["project_path"]
    )
    require(number(ask("核准项目数字 ID ")) == repo["gitlab_project_id"])
    require(ask("核准目标分支 ") == repo["target_branch"])
    (actor,) = data["users"]
    require(
        ask("核准本人平台 ID ") == actor
        and number(ask("核准本人 GitLab ID ")) == data["users"][actor]
    )
    if data.get("transport_policy", reg.HTTPS) == reg.HTTP:
        answer = "HTTP-GET" if network else "HTTP-LOCAL"
        require(
            ask(
                "受控内网明文风险、独立签发、隔离链路和本次窗口已核准，输入 "
                + answer
                + " "
            )
            == answer
        )
    else:
        require(ask("核准本次严格 HTTPS 绑定，输入 HTTPS ") == "HTTPS")


def validate(data):
    repo = pin(data)
    require(
        set(repo)
        <= {
            "repo_key",
            "project_path",
            "gitlab_project_id",
            "target_branch",
            "node_selector",
            "baseline",
            "repo_role",
            "display_name",
            *BOT_FIELDS,
        }
    )
    key = repo["repo_key"]
    (actor,) = data["users"]
    require(named_actor(actor) and len(actor) <= 64 and not contains_credentials(actor))
    require(
        data["project_id"].casefold() != "mall-core" and named_actor(data["project_id"])
    )
    require(data["org_id"].casefold() != "demo-196" and named_actor(data["org_id"]))
    require(
        named_actor(key)
        and key.casefold() not in {"order-api", "shop-web", "mall-gateway"}
    )
    require(not repo["project_path"].casefold().startswith("mall-core/"))
    require(data.get("real_delivery_allowed", False) is False)
    require(
        isinstance(data["name"], str)
        and data["name"].isprintable()
        and 0 < len(data["name"].strip()) <= len(data["name"]) <= 128
        and not contains_credentials(data["name"])
    )
    admission = data["admission"]
    require(
        set(admission)
        <= {
            "preview_mode",
            "command_profile",
            "read_allowed",
            "preview",
            "report",
            *RIGHTS,
        }
    )
    for flag in ("read_allowed", "preview", "report"):
        require(type(admission.get(flag, False)) is bool)
    for right in RIGHTS:
        require(admission.get(right, {}) in ({}, {actor: [key]}))
    adapter = GenericGitLabAdapter(data)
    with adapter.http:
        local = dict(admission, transport_policy=adapter.policy)
        if adapter.policy == reg.HTTP:
            local["controlled_http_origin"] = adapter.base
        record = ProjectRow(
            id=adapter.project,
            org_id=adapter.org,
            name=data["name"],
            policy_version=reg.identifier(data["policy_version"]),
            admission=local,
        )
        record.register_repositories(
            [
                dict(
                    repo_key=key,
                    display_name=repo.get("display_name", key),
                    remote_origin=adapter.base,
                    project_path=repo["project_path"],
                    gitlab_project_id=repo["gitlab_project_id"],
                    default_target_branch=repo["target_branch"],
                    node_selector=repo["node_selector"],
                    repo_role=repo.get("repo_role", "MODIFIABLE"),
                    workspace_kind=reg.REAL,
                    baseline=repo.get("baseline"),
                )
            ]
        )
        require(adapter.matches(record) and not adapter.write_enabled)
        for step in profile(record).steps:
            require(step.argv[0] in TOOLS and step.reviewed_files)


def installed(folder):
    require(not os.path.lexists(folder.parent / "binding.json"))
    if not any(directory(folder).iterdir()):
        return PrivateDict()
    configs = load_projects(folder)
    require(len({p.casefold() for p in configs}) == len(configs))
    return configs


def distinct(candidate, others):
    repo = pin(candidate)
    pair = candidate["credentials"][repo["repo_key"]]
    for other in others:
        for row in other["repos"]:
            require(
                set(pair.values()).isdisjoint(
                    other["credentials"][row["repo_key"]].values()
                )
            )
            if candidate["origin"] == other["origin"]:
                require(
                    row["gitlab_project_id"] != repo["gitlab_project_id"]
                    and row["project_path"].casefold()
                    != repo["project_path"].casefold()
                )
                for field in (BOT_FIELDS[::2], BOT_FIELDS[1::2]):
                    require({repo[k] for k in field}.isdisjoint(row[k] for k in field))


def enroll(folder, project, data, ca, ask):
    dest = folder / project
    dest.mkdir(mode=0o700)
    key = reg.identifier(pin(data)["repo_key"])
    write(dest / "project.json", json.dumps(data, allow_nan=False).encode())
    if ca is not None:
        write(dest / "ca.pem", ca)
    for role, prompt in (("delivery", "交付"), ("observer", "观察")):
        material = ask(prompt + "项目令牌 ")
        require(material == material.strip() and material == ask("再次输入同一枚令牌 "))
        require(material not in json.dumps(data, ensure_ascii=False))
        write(dest / (role + "." + key), material.encode())
    sync(dest)
    result = load_projects(folder)[project]
    validate(result)
    return result


def project_directory(root):
    folder = directory(root)
    for part in ("private", "infra", "projects"):
        folder /= part
        folder.mkdir(mode=0o700, exist_ok=True)
        directory(folder)
    return folder


def operate(root, command, project, ask):
    reg.identifier(project)
    require(command in {"stage", "compare", "rotate", "revoke", "step1"})
    folder = (
        project_directory(root)
        if command == "stage"
        else root / "private/infra/projects"
    )
    with exclusive(folder.parent):
        directory(root)
        configs = installed(folder)
        dest = folder / project
        old = configs.get(project)
        require((old is None) == (command == "stage"))
        if old is None:
            require(project.casefold() not in {p.casefold() for p in configs})
        else:
            validate(old)
            saved_ca = read(Path(old["ca_bundle"])) if "ca_bundle" in old else None
            if command != "step1":
                authorize(old, ask)
            require(installed(folder) == configs)
            if saved_ca is not None:
                require(read(Path(old["ca_bundle"])) == saved_ca)
        if command == "step1":
            from m1_step import verify

            return verify(old, ask)
        with tempfile.TemporaryDirectory(prefix=".enroll-", dir=folder.parent) as temp:
            scratch = Path(temp)
            if command == "revoke":
                require(ask("已停止使用并另向签发方撤销，输入 REMOVE ") == "REMOVE")
                require(installed(folder) == configs)
                activate(dest, scratch / "withdrawn")
                return True
            if command == "rotate":
                data = PrivateDict(old)
                data.pop("credentials")
                ca = read(Path(data.pop("ca_bundle"))) if "ca_bundle" in data else None
                replacement = identity(ask)
                for fields in (BOT_FIELDS[::2], BOT_FIELDS[1::2]):
                    require(
                        {replacement[k] for k in fields}.isdisjoint(
                            old["repos"][0][k] for k in fields
                        )
                    )
                data["repos"] = [dict(old["repos"][0], **replacement)]
            else:
                data, ca = collect(project, ask)
                authorize(data, ask)
            stage = project_directory(scratch)
            candidate = enroll(stage, project, data, ca, ask)
            distinct(
                candidate, (other for pid, other in configs.items() if pid != project)
            )
            if command == "compare":
                current = PrivateDict(old)
                previous = (
                    read(Path(current.pop("ca_bundle")))
                    if "ca_bundle" in current
                    else None
                )
                candidate.pop("ca_bundle", None)
                return current == candidate and ca == previous
            if old:
                key = pin(old)["repo_key"]
                require(
                    set(candidate["credentials"][key].values()).isdisjoint(
                        old["credentials"][key].values()
                    )
                )
            require(ask("已核准本次原子投递，输入 INSTALL ") == "INSTALL")
            require(installed(folder) == configs)
            activate(stage / project, dest, swap=old is not None)
            return True
