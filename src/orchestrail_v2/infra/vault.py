"""Single-writer private installation. The committed DB marker decides recovery."""

import ctypes
import json
import os
import re
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from ..diagnostics import PrivateDict
from ..persistence.models import ProjectRow
from ..workspace.platform import check_private, private_dir
from ..workspace.registry import identifier
from .gitlab_transition import _read_private, load_projects


class VaultBackend(Protocol):
    """Extension point for AES-256-GCM envelopes via ORCHESTRAIL_VAULT_KEY_FILE.

    The configured reader and writer must be upgraded together. Today only
    the local owner-only installation format is supported.
    """

    def load(self, root: Path) -> PrivateDict: ...

    def stage(self, directory: Path, config: PrivateDict) -> None: ...


def sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        check_private(directory, directory=True, descriptor=fd)
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, data):
    check_private(path.parent, directory=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags, 0o600), "wb") as stream:
        check_private(path, descriptor=stream.fileno())
        stream.write(data.encode())
        stream.flush()
        os.fsync(stream.fileno())


def rename(source, dest, *, swap=False):
    """No unlink gap and no fallback to a destructive replace."""
    lib = ctypes.CDLL(None, use_errno=True)
    a, b = os.fsencode(source), os.fsencode(dest)
    if sys.platform == "darwin":
        result = lib.renamex_np(a, b, 2 if swap else 4)
    else:
        result = lib.renameat2(-100, a, -100, b, 2 if swap else 1)
    if result:
        raise OSError("atomic directory activation failed")
    sync(source.parent)
    sync(dest.parent)


@contextmanager
def exclusive(directory, timeout=3):
    import fcntl

    # Same inode as the offline maintenance tool. Never lock a replaceable file.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        check_private(directory, directory=True, descriptor=fd)
        until = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise TimeoutError("private directory busy") from None
                time.sleep(0.01)
        yield
    finally:
        os.close(fd)


class LocalBackend:
    load = staticmethod(load_projects)

    def stage(self, directory, config):
        directory.mkdir(mode=0o700)
        data = PrivateDict(config)
        pairs = data.pop("credentials")
        pem = data.pop("ca_bundle_pem", None)
        data.pop("ca_bundle", None)
        write(directory / "project.json", json.dumps(data, ensure_ascii=False))
        if pem:
            write(directory / "ca.pem", pem)
        for key, pair in pairs.items():
            for role in ("delivery", "observer"):
                write(directory / (role + "." + identifier(key)), pair[role])
        sync(directory)
        sync(directory.parent)


def configured_root():
    value = os.getenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR")
    return Path(value) if value else None


def generation(root):
    path = root.parent / "projects.generation"
    if not path.exists() and not path.is_symlink():
        return 0
    value = _read_private(path, 32)
    if not re.fullmatch("[0-9]+", value):
        raise ValueError("invalid generation")
    return int(value)


class Vault:
    def __init__(self, root, backend: VaultBackend | None = None):
        self.root = Path(root)
        self.home = self.root.parent
        self.pending = self.home / "projects.pending"
        self.backend = backend or LocalBackend()

    def check(self):
        if (not self.root.is_absolute() or self.root.resolve() != self.root
                or self.root.parts[-3:] != ("private", "infra", "projects")):
            raise ValueError("invalid vault root")
        for path in (self.home.parent, self.home, self.root):
            private_dir(path)

    def _publish(self, path, data):
        fresh = self.home / "projects.next"
        write(fresh, data)
        os.replace(fresh, path)
        sync(self.home)

    def _paths(self, record):
        name = identifier(record["project"])
        tag = record["op"]
        if name.casefold() == "mall-core" or not re.fullmatch("[a-f0-9]{32}", tag):
            raise ValueError("invalid journal")
        return self.root / name, self.home / (".staging-" + tag), self.home / (".backup-" + tag)

    def reconcile_on_startup(self, db):
        self.check()
        with exclusive(self.home):
            self._recover(db)
            self.backend.load(self.root)

    def _recover(self, db):
        # A crash while publishing the intent cannot have touched the destination.
        (self.home / "projects.next").unlink(missing_ok=True)
        if not self.pending.exists() and not self.pending.is_symlink():
            return
        record = json.loads(_read_private(self.pending))
        dest, stage, backup = self._paths(record)
        project = db.get(ProjectRow, dest.name, populate_existing=True)
        committed = project and (project.onboarding or {}).get("installation") == record["op"]
        before = record["before"]
        for path in (dest, stage, backup):
            if path.exists() or path.is_symlink():
                check_private(path, directory=True)
        if committed:
            if dest.exists() == record["remove"]:
                raise ValueError("missing committed directory")
            if generation(self.root) < record["generation"]:
                self._publish(self.home / "projects.generation", str(record["generation"]))
        elif before is None:
            if dest.exists():
                rename(dest, stage)
        elif not dest.exists() or dest.stat().st_ino != before:
            # SIGKILL may arrive between the exchange and the backup rename.
            old = backup if backup.exists() else stage
            if old.stat().st_ino != before:
                raise ValueError("missing rollback directory")
            rename(old, dest, swap=dest.exists())
        sync(self.root)
        for path in (stage, backup):
            if path.exists():
                shutil.rmtree(path)
        sync(self.home)
        self.pending.unlink()
        sync(self.home)

    @contextmanager
    def locked(self, db):
        self.check()
        with exclusive(self.home):
            self._recover(db)
            yield self.backend.load(self.root)

    def commit(self, db, project, config, pilot, scope=None):
        """Caller holds locked() from uniqueness checks through publication."""
        tag = uuid4().hex
        dest = self.root / identifier(project.id)
        record = dict(
            project=project.id, op=tag, generation=generation(self.root) + 1,
            before=dest.stat().st_ino if dest.exists() else None, remove=config is None,
        )
        dest, stage, backup = self._paths(record)
        project.onboarding = dict(project.onboarding, installation=tag)
        replacement = None
        try:
            self._publish(self.pending, json.dumps(record))
            if config is None:
                rename(dest, backup)
            else:
                self.backend.stage(stage, config)
                rename(stage, dest, swap=record["before"] is not None)
                if stage.exists():
                    rename(stage, backup)
            # Re-read what is actually installed, including CA files, before commit.
            replacement = pilot.prepare_reload(self.backend.load(self.root))
            db.commit()
        except BaseException:
            if replacement:
                replacement.close()
            db.rollback()
            # Also handles loss of a commit acknowledgement. Never undo an
            # installation whose marker became durable in the same transaction.
            self._recover(db)
            raise
        try:
            self._recover(db)
            pilot.install(replacement, record["generation"], scope)
        finally:
            replacement.close()


def reconcile_on_startup(db, root=None):
    root = root or configured_root()
    if root:
        Vault(root).reconcile_on_startup(db)
