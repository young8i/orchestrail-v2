"""Only the frozen 0aa0c0e release, its local assets and this window's sealed packages."""

import base64
import hashlib
import json
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tempfile
import zlib

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from injection import directory, require
from m1_files import read, rename, sync, write
from orchestrail_v2.diagnostics import PrivateDict, run_child

NEW = "de8d9092f4dc5a69483ee7891935dede0759bff3"
NEW_DIGEST = "42bc1b6e70e2dd55bbd9208c02a1f67cf2984062fd2a4ddf3d53dc1516105f3c"
OLD = "0aa0c0e897059307ed9d24a864083ee90db3a556"
CODE = (
    "src",
    "deploy/mn01/access",
    "deploy/mn01/issuer.py",
    "migrations",
    "alembic.ini",
    "pyproject.toml",
    "uv.lock",
)
# SHA256 over sorted relative path, NUL and SHA256(file) for git archive OLD -- CODE.
SOURCE_DIGEST = "34e15157134a06e0cdd072f4c447e3a2ac43c6411f62ba0a05eb069a3296c636"
LABELS = ("db", "issuer", "api", "worker", "web")
ASSETS = ("edge.conf", "frontend/dist", "lab", *(label + ".plist" for label in LABELS))


def encode(value):
    return base64.b64encode(value).decode("ascii")


def decode(value):
    return base64.b64decode(value, validate=True)


class Vault:
    def __init__(self, source, copy, window, password):
        require(len(password) >= 24 and password.isprintable())
        self.root = source.root.parent / "m1-vault" / window
        self.context = json.dumps(
            [
                source.system,
                copy.system,
                str(source.root),
                str(copy.root),
                source.port,
                copy.port,
                source.drill,
                window,
                os.getuid(),
            ]
        ).encode()
        self.cipher = AESGCM(
            Scrypt(
                salt=hashlib.sha256(self.context).digest(), length=32, n=2**15, r=8, p=1
            ).derive(password.encode())
        )

    def create(self):
        self.root.parent.mkdir(mode=0o700, exist_ok=True)
        directory(self.root.parent)
        self.root.mkdir(mode=0o700)
        sync(self.root.parent)

    def save(self, path, payload):
        nonce = os.urandom(12)
        plain = zlib.compress(json.dumps(payload, sort_keys=True).encode())
        write(
            path,
            nonce
            + self.cipher.encrypt(nonce, plain, self.context + path.name.encode()),
        )
        require(self.open(path) == payload)

    def open(self, path):
        blob = read(path)
        value = self.cipher.decrypt(
            blob[:12], blob[12:], self.context + path.name.encode()
        )
        return json.loads(zlib.decompress(value), object_hook=PrivateDict)


def inspect_entry(path):
    info = path.lstat()
    require(
        path.resolve(strict=True) == path
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o7022
    )
    require(
        stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    return info


def collect(root, path, entries):
    info = inspect_entry(path)
    data = None
    if path.is_dir():
        for child in path.iterdir():
            collect(root, child, entries)
    else:
        with os.fdopen(
            os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as stream:
            require(os.path.samestat(info, os.fstat(stream.fileno())))
            data = encode(stream.read())
    entries[path.relative_to(root).as_posix()] = [
        stat.S_IMODE(info.st_mode),
        info.st_gid,
        data,
    ]


def digest_for(entries, scope):
    digest = hashlib.sha256()
    for name, (_, _, data) in sorted(entries.items()):
        if data is not None and any(
            name == path or name.startswith(path + "/") for path in scope
        ):
            digest.update(name.encode() + b"\0" + hashlib.sha256(decode(data)).digest())
    return digest.hexdigest()


def approved(entries):
    require(digest_for(entries, CODE) == SOURCE_DIGEST)
    require(entries["frontend/dist/index.html"][2] and entries["edge.conf"][2])
    for label in LABELS:
        plist = plistlib.loads(decode(entries[label + ".plist"][2]))
        require(
            plist["Label"] == "local.orchestrail.196." + label
            and plist["KeepAlive"] is True
        )


def capture(source, *, legacy):
    root = directory(source.root)
    entries = PrivateDict()
    for name in (*CODE, *ASSETS):
        path = root / name
        inspect_entry(path.parent)
        collect(root, path, entries)
    if legacy:
        approved(entries)
    return entries


def candidate(root, expected_assets):
    directory(root.parent)
    directory(root)
    items = PrivateDict()
    for name in (*CODE, "frontend/dist"):
        inspect_entry((root / name).parent)
        collect(root, root / name, items)
    require(
        digest_for(items, CODE) == NEW_DIGEST and items["frontend/dist/index.html"][2]
    )
    require(digest_for(items, ("frontend/dist",)) == expected_assets)
    return items


def install(source, entries, paths):
    root = source.root
    with tempfile.TemporaryDirectory(dir=root, prefix=".publish-") as tmp:
        staged = Path(tmp)
        stage_release(root, staged, entries, paths)
        for name in paths:
            rename(staged / name, root / name, swap=True)
            parent = (root / name).parent
            fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        sync(root)


def stage_release(root, folder, entries, paths):
    for name, (mode, group, data) in sorted(entries.items()):
        target = folder / name
        require(target.resolve() == target and target.is_relative_to(folder))
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if data is None:
            target.mkdir(mode=0o700)
        else:
            with target.open("xb") as out:
                out.write(decode(data))
                out.flush()
                os.fsync(out.fileno())
        os.chown(target, os.getuid(), group)
        target.chmod(mode)
    for name in paths:
        inspect_entry((root / name).parent)
        inspect_entry(root / name)


def recover_release(source, entries):
    approved(entries)
    install(source, entries, (*CODE, *ASSETS))
    require(capture(source, legacy=True) == entries)


def check_health(source):
    # One short-lived isolated process, with the restored app, no listener and no worker.
    root = source.root
    python = Path(sys.executable) if source.drill else root / "bin/python3.12"
    result = run_child(
        [python, "-IB", Path(__file__).with_name("m1_health.py"), str(source.port)],
        cwd=root,
        env=dict(HOME=str(root), PATH="/usr/bin:/bin", LANG="en_US.UTF-8"),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        shell=False,
        timeout=30,
    )
    require(result.returncode == 0 and not result.stdout)
