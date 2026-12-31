"""Separate operator entry point. No deployment, migration, credentials or mappings in argv."""

import getpass
import json
import logging
import os
from pathlib import Path
import plistlib
import re
import resource
import sys
import warnings

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "src")]
import injection  # noqa: E402
from injection import directory, require  # noqa: E402
from m1 import console  # noqa: E402
from m1_files import exclusive, read, sync, write  # noqa: E402
from m1_pg import Target  # noqa: E402
from m1_window import PREFIX, launch  # noqa: E402

SERVICES = ("control", "node", "relay", "m2-api")


def template(root, role):
    require(role in SERVICES)
    return plistlib.dumps(
        dict(
            Label=PREFIX + role,
            WorkingDirectory=str(root),
            RunAtLoad=True,
            KeepAlive=False,
            ProcessType="Background",
            Umask=0o077,
            SoftResourceLimits={"Core": 0},
            StandardOutPath="/dev/null",
            StandardErrorPath="/dev/null",
            ProgramArguments=[
                "/usr/bin/env",
                "-i",
                "PATH=" + injection.PATH,
                "HOME=" + str(root),
                "TMPDIR=" + str(root / "tmp"),
                "LANG=en_US.UTF-8",
                str(root / "bin/python3.12"),
                "-IB",
                str(root / "deploy/mn01/access/service.py"),
                role,
            ],
        )
    )


def prepare(root, ask):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    signing = Ed25519PrivateKey.generate()
    node = ask("新节点 ID ")
    values = dict(
        injection.M2_RUNTIME,
        ORCHESTRAIL_NODE=node,
        ORCHESTRAIL_TEMPORAL_TASK_QUEUE="orchestrail-node-" + node,
    )
    trust = {
        node: dict(
            org_id=ask("组织 "),
            endpoint=injection.PREVIEW,
            key=ask("本次独立控制通道签名材料 "),
            renewal_public=signing.public_key().public_bytes_raw().hex(),
        )
    }
    require(ask("确认专属命名空间和新队列，输入 ISOLATED ") == "ISOLATED")
    folder = root / "private/infra/m2"
    created = []
    folder.mkdir(mode=0o700)
    try:
        # Only the local operator reads this key. No launchd service gets it.
        path = folder.parent / "renewal.key"
        write(path, signing.private_bytes_raw())
        created.append(path)
        for name, value in {"trust.json": json.dumps(trust), **values}.items():
            write(folder / name, value.encode())
            created.append(folder / name)
        injection.isolated(root, "node")
        projects = folder.parent / "projects"
        projects.mkdir(mode=0o700, exist_ok=True)
        directory(projects)
        for role in SERVICES:
            path = root / (role + ".plist")
            write(path, template(root, role))
            created.append(path)
    except BaseException:
        for path in reversed(created):
            path.unlink()
        folder.rmdir()
        sync(folder.parent)
        raise
    return True


def supervise(root, action):
    require(action in ("start", "stop", "status"))
    domain = f"gui/{os.getuid()}"
    run = directory(root / "run")
    flag = run / "m2.stopped"

    def label(name):
        return domain + "/" + PREFIX + name

    if action == "stop":
        if not os.path.lexists(flag):
            write(flag, b"closed")
        require(read(flag) == b"closed")
        for name in (*reversed(SERVICES), "worker", "api"):
            key = label(name)
            require(launch("disable", key).returncode == 0)
            if launch("print", key).returncode == 0:
                require(launch("bootout", key).returncode == 0)
            require(launch("print", key).returncode == 113)
        return True

    require(not os.path.lexists(run / "m1.frozen"))
    disabled = launch("print-disabled", domain)
    require(disabled.returncode == 0)
    for name in ("worker", "api"):
        require(launch("print", label(name)).returncode == 113)
        require(
            re.search(
                rb'"' + re.escape((PREFIX + name).encode()) + rb'"\s*=>\s*disabled',
                disabled.stdout,
            )
        )
    if action == "status":
        require(not os.path.lexists(flag))
        for name in SERVICES:
            state = launch("print", label(name))
            require(state.returncode == 0 and b"state = running" in state.stdout)
        return True

    for name in SERVICES:
        require(launch("print", label(name)).returncode == 113)
        require(read(root / (name + ".plist")) == template(root, name))
    require(read(flag) == b"closed")
    require(
        read(root / "edge.conf")
        == (root / "deploy/mn01/access/edge.conf")
        .read_text()
        .replace("@ROOT@", str(root))
        .encode()
    )
    try:
        flag.unlink()
        sync(run)
        for name in SERVICES:
            injection.settings(root, name)
        for name in SERVICES:
            require(launch("enable", label(name)).returncode == 0)
            require(
                launch("bootstrap", domain, str(root / (name + ".plist"))).returncode
                == 0
            )
        return supervise(root, "status")
    except BaseException:
        supervise(root, "stop")
        raise


def operate(root, args, ask):
    from sqlalchemy.orm import Session
    from m2_registry import bind, provision_identities, reconcile
    from m2_engineer import authorize, disable_direct, enable_direct

    require(len(args) == 1)
    action = args[0]
    with exclusive(directory(root / "private") / "infra"):
        if action in ("start", "stop", "status"):
            if action == "start":
                require(ask("确认已批准独立运行窗口，输入 START ") == "START")
            return supervise(root, action)
        if action == "disable-direct":
            return disable_direct(root, ask)
        if action not in ("check", "revoke"):
            require(not os.path.lexists(root / "run/m1.frozen"))
        if action == "approve":
            from m2_registry import approve

            return approve(root / "private", ask)
        if action == "bind":
            return bind(root / "private", ask)
        if action == "prepare":
            return prepare(root, ask)
        if action == "revoke":
            return authorize(root, None, ask, revoke=True)
        require(action in ("check", "register", "withdraw", "grant", "enable-direct", "renew",
                           "provision-identities"))
        target = Target(root, ask("预登记集群标识 "))
        with target.connection() as conn, Session(conn, autoflush=False) as db:
            require(
                conn.exec_driver_sql(
                    "SELECT version_num FROM alembic_version"
                ).scalar_one()
                == "0009"
            )
            if action == "provision-identities":
                from m1_audit import audit
                from service import ROLE_OWNER, install_onboarding

                require(read(root / "run/m2.stopped") == b"closed")
                org = ask("复核组织 ")
                require(ask("核准 0009 窄授权函数与独立身份，输入 PROVISION ") == "PROVISION")
                conn.exec_driver_sql(
                    "LOCK TABLE projects, users, project_roles IN SHARE ROW EXCLUSIVE MODE"
                )
                if not conn.exec_driver_sql("SELECT to_regrole(%s)", (ROLE_OWNER,)).scalar_one():
                    install_onboarding(conn)
                audit(conn, "0009")
                return provision_identities(db, root / "private", org)
            if action == "grant":
                return authorize(root, db, ask)
            if action == "renew":
                from m2_runtime import renew_checkout

                return renew_checkout(root, db, ask)
            project = ask("项目 ID ")
            security = ask("独立安全员平台 ID（逗号分隔，可空） ").split(",")
            security = [] if security == [""] else security
            if action != "check":
                require(ask("核准操作，重复输入操作名 ") == action)
                conn.exec_driver_sql(
                    "LOCK TABLE projects, users, project_roles IN SHARE ROW EXCLUSIVE MODE"
                )
            if action == "enable-direct":
                require(reconcile(db, root, project, "check", security))
                return enable_direct(root, db, project, ask)
            return reconcile(db, root, project, action, security)


def main(args):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            warnings.simplefilter("error", getpass.GetPassWarning)
            root = console()
            require(Path.cwd() == root)
            ok = operate(root, args, getpass.getpass) is True
    except BaseException:
        ok = False
    print("ok=true" if ok else "ok=false")
    return int(not ok)


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    raise SystemExit(main(sys.argv[1:]))
