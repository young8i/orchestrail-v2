"""Sealed maintenance window. There is deliberately no automatic reopen operation."""

import hashlib
import os
from pathlib import Path
import pwd
import re
import subprocess
import tempfile
import time

import psycopg

from injection import require
from m1_audit import audit
from m1_files import activate, exclusive, read, sync, write
from m1_migrate import restore, upgrade
from m1_pg import DB, Target, blank, quiet, separate
from m1_release import (
    CODE,
    NEW,
    OLD,
    Vault,
    candidate,
    capture,
    check_health,
    decode,
    encode,
    install,
    recover_release,
)
from orchestrail_v2.diagnostics import PrivateDict, run_child

WRITERS = ("web", "worker", "api", "review", "issuer")
PREFIX = "local.orchestrail.196."


def launch(*args):
    return run_child(
        ["/bin/launchctl", *args],
        env=dict(PATH="/usr/bin:/bin"),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
        shell=False,
    )


class Fence:
    def __init__(self, source):
        self.source = source
        self.domain = f"gui/{os.getuid()}"
        self.flag = source.run / "m1.frozen"

    def writers(self):
        if os.path.lexists(self.source.run.parent / "private/infra/m2"):
            return ("web", "relay", "node", "control", "m2-api", *WRITERS[1:])
        return WRITERS

    def blocked(self):
        require(read(self.flag) == b"closed")
        if self.source.drill:
            return True
        status = launch("print-disabled", self.domain)
        require(status.returncode == 0)
        for name in self.writers():
            label = PREFIX + name
            require(
                re.search(
                    rb'"' + re.escape(label.encode()) + rb'"\s*=>\s*disabled',
                    status.stdout,
                )
            )
            require(launch("print", self.domain + "/" + label).returncode == 113)
        db = launch("print", self.domain + "/" + PREFIX + "db")
        return db.returncode == 0 and b"state = running" in db.stdout

    def freeze(self):
        if not self.source.drill:
            for name in self.writers():
                service = self.domain + "/" + PREFIX + name
                require(launch("disable", service).returncode == 0)
                if launch("print", service).returncode == 0:
                    require(launch("bootout", service).returncode == 0)
        if not os.path.lexists(self.flag):
            write(self.flag, b"closed")
        require(self.blocked())


def peer(review):
    account = pwd.getpwuid(os.getuid()).pw_name
    roles = ["ot196_owner", "ot196_api", "ot196_worker"]
    if review:
        roles.append("ot196_review")
    return PrivateDict(
        {
            "pg_ident.conf": "".join(
                f"local196 {account} {r}\n" for r in roles
            ).encode(),
            "pg_hba.conf": (
                "local postgres ot196_owner peer map=local196\n"
                f"local ot196 {','.join(roles)} peer map=local196\n"
            ).encode(),
        }
    )


def peer_files(source):
    return PrivateDict({k: read(source.root / "data" / k) for k in peer(False)})


def update_peer(source, review):
    old, new = peer(False), peer(True)
    current = peer_files(source)
    require(all(current[k] in (old[k], new[k]) for k in old))
    desired = new if review else old
    folder = source.root / "data"
    with tempfile.TemporaryDirectory(dir=folder, prefix=".peer-") as private:
        for name, value in desired.items():
            path = Path(private) / name
            write(path, value)
            activate(path, folder / name, swap=True)
    require(peer_files(source) == desired)
    with source.connection() as db:
        require(db.exec_driver_sql("SELECT pg_reload_conf()").scalar_one())
        require(
            not db.exec_driver_sql("""SELECT EXISTS (
            SELECT FROM pg_hba_file_rules WHERE error IS NOT NULL
            UNION ALL SELECT FROM pg_ident_file_mappings WHERE error IS NOT NULL)""").scalar_one()
        )
    role = "ot196_review" if review else "ot196_api"
    for attempt in range(10):
        try:
            with psycopg.connect(
                host=str(source.run),
                dbname=DB,
                user=role,
                port=source.port,
                passfile="/dev/null/disabled",
                connect_timeout=3,
            ) as db:
                require(
                    db.execute(
                        "SELECT current_user,current_database(),inet_client_addr()"
                    ).fetchone()
                    == (role, DB, None)
                )
                return
        except psycopg.OperationalError:
            if attempt == 9:
                raise
            time.sleep(0.1)


def freeze_data(db):
    quiet(db)
    tables = db.exec_driver_sql("""SELECT string_agg(quote_ident(tablename),',' ORDER BY tablename)
        FROM pg_tables WHERE schemaname='public'""").scalar_one()
    # Acquire the data locks before exporting the snapshot so no pre-lock writer is lost.
    db.exec_driver_sql("LOCK TABLE " + tables + " IN SHARE MODE NOWAIT")
    quiet(db)


def settled(db):
    require(
        not db.exec_driver_sql("""SELECT EXISTS (
        SELECT FROM outbox_commands WHERE dispatch_status NOT IN ('ACKED','CANCELLED','RECONCILED')
        UNION ALL SELECT FROM ai_usage_ledger WHERE status='RUNNING'
        UNION ALL SELECT FROM task_runs WHERE status IN
            ('PLANNING','RUNNING','CANCELLING','STOP_UNKNOWN')
        UNION ALL SELECT FROM test_service_leases WHERE status IN ('READY','STARTING')
        UNION ALL SELECT FROM deliveries WHERE mode='REAL' AND real_remote_writes<>0
        UNION ALL SELECT FROM decisions d JOIN tasks t ON t.id=d.task_id
            WHERE d.status='OPEN' AND (d.revision_id<>t.current_revision_id
                OR t.active_run_id IS DISTINCT FROM d.run_id))""").scalar_one()
    )


def access_state(db):
    # Never silently reactivate a session or restore an account revoked since the snapshot.
    digest = hashlib.sha256()
    for name in ("users", "project_roles", "sessions"):
        for row in db.exec_driver_sql(
            f"SELECT row_to_json(t)::text FROM {name} t ORDER BY 1"
        ):
            digest.update(row[0].encode() + b"\0")
    return digest.hexdigest()


class Window:
    def __init__(self, source, copy, window, password):
        require(re.fullmatch(r"[a-zA-Z0-9_-]{12,64}", window))
        self.source, self.copy = source, copy
        self.fence = Fence(source)
        self.vault = Vault(source, copy, window, password)
        self.bundle = source.root.parent / "m1-candidate" / window
        self.mark = source.run / "m1.verified"
        self.base = self.vault.root / "before.sealed"
        self.delta = self.vault.root / "delta.sealed"

    def snapshot(self, db, path, revision):
        legacy = revision == "0005"
        report = audit(db, revision)
        assets = capture(self.source, legacy=legacy)
        config = peer_files(self.source)
        if legacy:
            require(config == peer(False))
        else:
            require(all(config[k] in (peer(False)[k], peer(True)[k]) for k in config))
        archive = self.source.dump(db)
        require(
            self.fence.blocked()
            and assets == capture(self.source, legacy=legacy)
            and peer_files(self.source) == config
            and audit(db, revision) == report
        )
        package = PrivateDict(
            archive=encode(archive),
            report=report,
            access=access_state(db),
            files=assets,
            peer={k: encode(v) for k, v in config.items()},
            release=OLD if legacy else NEW,
        )
        self.vault.save(path, package)
        return self.vault.open(path)

    def verified(self):
        require(
            self.vault.open(self.mark)
            == {"verified": hashlib.sha256(read(self.base)).hexdigest()}
        )
        package = self.vault.open(self.base)
        require(package["release"] == OLD and package["report"]["revision"] == "0005")
        with self.copy.connection() as db:
            quiet(db)
            require(audit(db, "0005") == package["report"])
        return package

    def apply(self, assets):
        source, copy = self.source, self.copy
        separate(source, copy)
        with exclusive(source.run):
            require(
                not os.path.lexists(self.mark) and not os.path.lexists(self.fence.flag)
            )
            with source.connection() as db:
                audit(db, "0005")
            with copy.connection() as db:
                blank(db)
            incoming = candidate(self.bundle, assets)
            self.vault.create()
            self.fence.freeze()
            with source.connection() as db:
                freeze_data(db)
                settled(db)
                before = self.snapshot(db, self.base, "0005")
                check_health(source)
                with copy.connection() as blank_db:
                    restore(blank_db, copy, decode(before["archive"]), before["report"])
                with copy.connection() as restored:
                    quiet(restored)
                    require(audit(restored, "0005") == before["report"])
                self.vault.save(
                    self.mark,
                    dict(verified=hashlib.sha256(read(self.base)).hexdigest()),
                )
                require(self.verified() == before and self.fence.blocked())
                source.identity(db)
                quiet(db)
                require(capture(source, legacy=True) == before["files"])
                upgrade(db, before["report"])
            install(source, incoming, (*CODE, "frontend/dist"))
            current = capture(source, legacy=False)
            require(all(current[k] == value for k, value in incoming.items()))
            require(self.fence.blocked())
            update_peer(source, True)
            with source.connection() as db:
                audit(db, "0008")
            return self.fence.blocked()

    def rollback(self, disposition):
        source = self.source
        require(not source.restore)
        source.check()
        with exclusive(source.run):
            self.fence.freeze()
            require(disposition == "PRESERVE-AND-RECONCILE")
            separate(source, self.copy)
            require(self.mark.exists())
            self.vault.open(self.mark)
            with source.connection() as db:
                freeze_data(db)
                failure = self.snapshot(db, self.delta, "0008")
                settled(db)
                before = self.verified()
                require(failure["access"] == before["access"])
                require(self.fence.blocked() and self.vault.open(self.delta) == failure)
                source.identity(db)
                quiet(db)
                require(capture(source, legacy=False) == failure["files"])
                restore(db, source, decode(before["archive"]), before["report"])
                recover_release(source, before["files"])
                require(self.fence.blocked())
            update_peer(source, False)
            with source.connection() as db:
                require(audit(db, "0005") == before["report"])
            check_health(source)
            require(
                self.fence.blocked() and capture(source, legacy=True) == before["files"]
            )
            activate(self.mark, self.vault.root / "rolled-back")
            sync(self.vault.root)
            return True


def maintenance(root, command, ask):
    require(command in {"upgrade", "rollback"})
    source = Target(root, ask("预登记源集群标识 "))
    copy = Target(
        Path(ask("独立临时恢复根目录 ")),
        ask("预登记恢复集群标识 "),
        int(ask("恢复套接字端口 ")),
        restore=True,
    )
    window = ask("本次批准的唯一窗口号 ")
    require(
        ask("确认原版、外部隔离、材料、信任、依赖、无在途外写及停机批准，输入 FREEZE ")
        == "FREEZE"
    )
    password = ask("本窗口独立高熵保管口令 ")
    require(password == ask("再次输入保管口令 "))
    work = Window(source, copy, window, password)
    if command == "upgrade":
        return work.apply(ask("已核准候选前端发行包 SHA256 "))
    return work.rollback(ask("批准保留增量另行对账才输入 PRESERVE-AND-RECONCILE "))
