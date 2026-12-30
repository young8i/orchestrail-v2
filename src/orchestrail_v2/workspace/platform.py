"""Platform-specific controls for the node's private state."""

import os
import re
import shutil
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath

from ..diagnostics import PrivateDict, run_child


def family():
    return "windows" if os.name == "nt" else "darwin" if sys.platform == "darwin" else "linux"


def docker_endpoint():
    if family() == "windows":
        allowed = ("npipe:////./pipe/docker_engine",)
    else:
        allowed = ("unix:///var/run/docker.sock", "unix:///run/docker.sock")
        if family() == "darwin":
            allowed += ("unix://" + str(Path.home() / ".docker/run/docker.sock"),)
    selected = os.getenv("DOCKER_HOST", allowed[0])
    if selected not in allowed:
        raise ValueError("unapproved container endpoint")
    return selected


def indirect(path):
    return path.is_symlink() or path.is_junction()


def relative(value):
    # Apply both grammars even on POSIX. Trailing dots, short aliases, ADS and
    # device names can refer to an entirely different file on another node.
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise ValueError("invalid path")
    parts = value.split("/")
    for part in parts:
        if (
            not part
            or part.endswith((".", " "))
            or re.search(r'[\\:*?"<>|~\x00-\x1f\x7f]', part)
            or PureWindowsPath(part).is_reserved()
            or part.casefold() == ".git"
        ):
            raise ValueError("invalid component")
    return parts


def child(root: Path, value: str, *, internal=False):
    if indirect(root):
        raise ValueError("indirect root")
    base = root.resolve(strict=False)
    path = base
    for part in [value] if internal and value == ".git" else relative(value):
        path /= part
        if indirect(path):
            raise ValueError("indirect workspace")
    resolved = path.resolve(strict=False)
    if not resolved.is_relative_to(base) or path != resolved:
        raise ValueError("outside workspace")
    return path


def private_dir(path):
    if indirect(path):
        raise ValueError("indirect directory")
    path.mkdir(mode=0o700, exist_ok=True)
    check_private(path, directory=True)
    return path


def _windows_acl(path):
    # Resolve principals as SIDs, without depending on localized group names.
    # Fail closed on inherited broad entries, missing DACL or lookup failure.
    script = r"""
$ErrorActionPreference = 'Stop'
$id = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$acl = Get-Acl -LiteralPath $env:OT_PRIVATE_PATH
$type = [Security.Principal.SecurityIdentifier]
if ($acl.GetOwner($type).Value -ne $id) {exit 1}
$rules = $acl.GetAccessRules($true,$true,$type)
if (!$rules.Count) {exit 1}
foreach ($ace in $rules) {
  if ($ace.AccessControlType -eq 'Allow' -and
      $ace.IdentityReference.Value -notin @($id,'S-1-5-18','S-1-5-32-544')) {exit 1}
}
"""
    system = Path(os.environ["SystemRoot"])
    result = run_child(
        [
            str(system / "System32/WindowsPowerShell/v1.0/powershell.exe"),
            "-NoLogo",
            "-NonInteractive",
            "-NoProfile",
            "-Command",
            script,
        ],
        env=PrivateDict(SystemRoot=str(system), OT_PRIVATE_PATH=str(path)),
        shell=False,
        timeout=5,
        capture_output=True,
    )
    if result.returncode:
        raise ValueError("private ACL required")


def check_private(path, *, directory=False, descriptor=None):
    if indirect(path):
        raise ValueError("indirect private state")
    entry = path.stat(follow_symlinks=False)
    if descriptor is not None and not os.path.samestat(entry, os.fstat(descriptor)):
        raise ValueError("changed private state")
    if directory:
        if not stat.S_ISDIR(entry.st_mode):
            raise ValueError("private directory required")
    elif not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise ValueError("private file required")
    if os.name == "nt":
        _windows_acl(path)
    elif entry.st_uid != os.getuid() or stat.S_IMODE(entry.st_mode) != (
        0o700 if directory else 0o600
    ):
        raise ValueError("private permissions required")


def _lock(fd, release=False):
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def exclusive(path, timeout=5):
    if indirect(path):
        raise ValueError("indirect lock")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+") as handle:
        fd = handle.fileno()
        check_private(path, descriptor=fd)
        until = time.monotonic() + timeout
        while True:
            try:
                _lock(fd)
                break
            except OSError:
                if time.monotonic() >= until:
                    from ..api.errors import fail

                    fail(503, "REAL_REPO_MIRROR_UNAVAILABLE", reason="LOCK_TIMEOUT")
                time.sleep(0.025)
        try:
            yield handle
        finally:
            _lock(fd, True)


def remove_tree(path):
    if indirect(path):
        raise ValueError("indirect cleanup")
    for retry in range(6):
        try:
            if path.exists():
                shutil.rmtree(path)
            return
        except OSError:
            if retry == 5 or os.name != "nt":
                raise
            time.sleep(0.05 * (2**retry))
