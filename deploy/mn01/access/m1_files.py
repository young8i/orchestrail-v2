"""Owner-only files and atomic activation on the local installation filesystem."""

from contextlib import contextmanager
import ctypes
import fcntl
import os
import sys

from injection import directory, require
from orchestrail_v2.workspace.platform import check_private


@contextmanager
def exclusive(path):
    fd = os.open(directory(path), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        require(os.path.samestat(os.fstat(fd), path.lstat()))
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def sync(folder):
    fd = os.open(directory(folder), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read(path):
    directory(path.parent)
    check_private(path)
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb"
    ) as file:
        check_private(path, descriptor=file.fileno())
        return file.read()


def write(path, data):
    directory(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as file:
            require(file.write(data) == len(data))
            file.flush()
            os.fsync(file.fileno())
        require(read(path) == data)
        sync(path.parent)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def rename(source, dest, *, swap=False):
    # Fail closed if the filesystem has no exclusive rename / directory exchange.
    lib = ctypes.CDLL(None, use_errno=True)
    a, b = os.fsencode(source), os.fsencode(dest)
    if sys.platform == "darwin":
        result = lib.renamex_np(a, b, 2 if swap else 4)  # RENAME_SWAP / RENAME_EXCL
    else:
        result = lib.renameat2(-100, a, -100, b, 2 if swap else 1)
    require(result == 0)


def activate(source, dest, *, swap=False):
    directory(source.parent)
    directory(dest.parent)
    rename(source, dest, swap=swap)
    try:
        sync(source.parent)
        sync(dest.parent)
    except BaseException:
        rename(dest, source, swap=swap)
        raise
