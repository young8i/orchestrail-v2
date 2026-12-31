"""PG 16.16 only. Neither a DSN nor a maintenance database is accepted."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess

import psycopg
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from injection import clean_environment, directory, require
from orchestrail_v2.diagnostics import run_child

OWNER = "ot196_owner"
DB = "ot196"
BIN = Path("pg/Cellar/postgresql@16/16.16/bin")
TEMP = Path("/tmp").resolve()


def binary(argv, data=None, deps=None):
    env = dict(
        PATH="/usr/bin:/bin",
        LC_ALL="C",
        PGPASSFILE=os.devnull,
        PGSERVICEFILE=os.devnull,
        PGCONNECT_TIMEOUT="5",
    )
    if deps:
        env["DYLD_LIBRARY_PATH"] = str(deps)
    result = run_child(
        argv,
        input=data,
        stdin=subprocess.DEVNULL if data is None else None,
        env=env,
        capture_output=True,
        timeout=300,
        shell=False,
    )
    require(result.returncode == 0)
    return result.stdout


@dataclass(frozen=True, repr=False)
class Target:
    root: Path
    system: str
    port: int = 28446
    database: str = DB
    host: Path | None = None
    drill: bool = False
    restore: bool = False
    tools: Path | None = None

    @property
    def run(self):
        return self.root / "run"

    def tool(self, name, *args, data=None):
        home = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Orchestrail196"
        folder = self.tools if self.drill else home / BIN
        exe = folder / name
        require(exe.is_absolute() and exe.resolve(strict=True) == exe)
        info = exe.stat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid in (0, os.getuid())
            and not info.st_mode & 0o022
        )
        deps = None if self.drill else home / "pg/deps"
        if deps:
            require(deps.resolve(strict=True) == deps)
        version = binary([exe, "--version"], deps=deps)
        require(re.search(rb"\(PostgreSQL\) 16\.16(?:\s|$)", version))
        return binary([exe, *args], data, deps)

    def check(self):
        clean_environment()
        require(os.getuid() == os.geteuid() != 0)
        require(type(self.restore) is bool and type(self.drill) is bool)
        require(
            type(self.port) is int
            and self.database == DB
            and self.host in (None, self.run)
        )
        require(re.fullmatch(r"[1-9][0-9]{15,19}", self.system))
        require(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(self.root)))
        if self.drill or self.restore:
            require(
                self.root.parent.parent == TEMP
                and self.root.name == ("restore" if self.restore else "source")
            )
            require(re.fullmatch(r"m1-[a-zA-Z0-9_-]{8,40}", self.root.parent.name))
            directory(self.root.parent)
            require(49152 <= self.port <= 65535)
        else:
            require(
                self.root == Path(pwd.getpwuid(os.getuid()).pw_dir) / "Orchestrail196"
                and self.port == 28446
            )
        require(self.drill == (self.tools is not None))
        directory(self.root)
        directory(self.run)
        data = directory(self.root / "data")
        require(
            all(
                not (data / path).is_symlink()
                for path in (
                    "PG_VERSION",
                    "global",
                    "global/pg_control",
                    "postmaster.pid",
                    "pg_wal",
                    "postgresql.conf",
                    "pg_ident.conf",
                    "pg_hba.conf",
                    "pg_tblspc",
                )
            )
        )
        require(not any((data / "pg_tblspc").iterdir()))
        pid = (data / "postmaster.pid").read_text().splitlines()
        require(pid[1] == str(data) and pid[3:6] == [str(self.port), str(self.run), ""])
        require((data / "PG_VERSION").read_text() == "16\n")
        for path in ("postmaster.pid", "PG_VERSION", "global/pg_control"):
            info = (data / path).lstat()
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid()
                and info.st_nlink == 1
            )
        socket = (self.run / f".s.PGSQL.{self.port}").lstat()
        require(
            stat.S_ISSOCK(socket.st_mode)
            and socket.st_uid == os.getuid()
            and socket.st_nlink == 1
        )
        control = self.tool("pg_controldata", str(data)).decode()
        require(
            re.search(
                r"^Database system identifier:\s+" + self.system + "$", control, re.M
            )
        )
        return socket

    def identity(self, db):
        row = db.exec_driver_sql("""SELECT current_database(), current_user, session_user,
            inet_server_addr(), inet_client_addr(), current_setting('port'),
            current_setting('data_directory'), current_setting('server_version_num'),
            current_setting('unix_socket_directories'), current_setting('listen_addresses'),
            system_identifier::text, pg_is_in_recovery(), current_setting('hba_file'),
            current_setting('ident_file') FROM pg_control_system()""").one()
        require(
            tuple(row)
            == (
                DB,
                OWNER,
                OWNER,
                None,
                None,
                str(self.port),
                str(self.root / "data"),
                "160016",
                str(self.run),
                "",
                self.system,
                False,
                str(self.root / "data/pg_hba.conf"),
                str(self.root / "data/pg_ident.conf"),
            )
        )
        require(
            db.exec_driver_sql("""SELECT count(*) FROM pg_database
            WHERE datname NOT IN ('template0','template1','postgres','ot196')""").scalar_one()
            == 0
        )
        require(
            db.exec_driver_sql("""SELECT pg_get_userbyid(datdba) FROM pg_database
            WHERE datname='ot196'""").scalar_one()
            == OWNER
        )

    @contextmanager
    def connection(self):
        before = self.check()

        def connect():
            return psycopg.connect(
                host=str(self.run),
                port=self.port,
                dbname=DB,
                user=OWNER,
                connect_timeout=5,
                passfile="/dev/null/disabled",
                sslmode="disable",
                options="-c search_path=public -c lock_timeout=5s",
            )

        engine = create_engine(
            "postgresql+psycopg://",
            creator=connect,
            poolclass=NullPool,
            hide_parameters=True,
            isolation_level="READ COMMITTED",
        )
        try:
            with engine.begin() as db:
                self.identity(db)
                require(os.path.samestat(before, self.check()))
                db.exec_driver_sql("SET LOCAL search_path=public")
                yield db
        finally:
            engine.dispose()

    def dump(self, db):
        self.identity(db)
        self.check()
        snapshot = db.exec_driver_sql("SELECT pg_export_snapshot()").scalar_one()
        archive = self.tool(
            "pg_dump",
            "--host",
            str(self.run),
            "--port",
            str(self.port),
            "--username",
            OWNER,
            "--no-password",
            "--format=custom",
            "--inserts",
            "--rows-per-insert=128",
            "--snapshot",
            snapshot,
            "--dbname",
            DB,
        )
        self.identity(db)
        self.check()
        return archive

    def replay(self, db, archive):
        self.identity(db)
        # pg_restore never chooses a connection. Execute its non-COPY SQL on the
        # already pinned transaction. Remove only the two outer psql guard lines.
        sql = self.tool("pg_restore", "--exit-on-error", "--file=-", data=archive)
        guards = re.findall(rb"^\\(un)?restrict ([a-zA-Z0-9]+)$", sql, re.M)
        require(
            len(guards) == 2
            and guards[0][0] == b""
            and guards[1][0] == b"un"
            and guards[0][1] == guards[1][1]
        )
        for prefix in (b"\\restrict ", b"\\unrestrict "):
            sql = sql.replace(prefix + guards[0][1] + b"\n", b"", 1)
        db.connection.driver_connection.execute(sql, prepare=False)
        db.exec_driver_sql("SET LOCAL search_path=public")


def separate(source, restore):
    require(not source.restore and restore.restore and source.drill == restore.drill)
    require(type(source.drill) is bool and type(restore.drill) is bool)
    require(source.system != restore.system and source.root != restore.root)
    if source.drill:
        require(restore.root.parent == source.root.parent)
    require(not os.path.samestat(source.check(), restore.check()))
    require(not os.path.samefile(source.root / "data", restore.root / "data"))


def quiet(db):
    db.exec_driver_sql("SELECT pg_stat_clear_snapshot()")
    require(
        not db.exec_driver_sql("""SELECT EXISTS (
        SELECT FROM pg_stat_activity WHERE pid<>pg_backend_pid() AND backend_type='client backend'
        UNION ALL SELECT FROM pg_prepared_xacts
        UNION ALL SELECT FROM pg_replication_slots)""").scalar_one()
    )


def blank(db):
    quiet(db)
    require(
        not db.exec_driver_sql("""SELECT EXISTS (
        SELECT FROM pg_namespace WHERE nspname !~ '^pg_'
          AND nspname NOT IN ('public','information_schema')
        UNION ALL SELECT FROM pg_class WHERE relnamespace='public'::regnamespace
        UNION ALL SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace
        UNION ALL SELECT FROM pg_type WHERE typnamespace='public'::regnamespace
        UNION ALL SELECT FROM pg_roles WHERE rolname !~ '^pg_' AND rolname<>'ot196_owner'
        UNION ALL SELECT FROM pg_largeobject_metadata
        UNION ALL SELECT FROM pg_extension WHERE extname<>'plpgsql')""").scalar_one()
    )
