"""Isolated M-1 operator commands. Only a boolean crosses the console boundary."""

import getpass
import logging
import os
from pathlib import Path
import pwd
import re
import resource
import sys
import warnings

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2]
sys.path[:0] = [str(HERE), str(SOURCE / "src")]
from injection import clean_environment, directory, require  # noqa: E402


def check_console_environment():
    clean_environment()
    require(sys.flags.isolated and sys.dont_write_bytecode)
    allowed = {"PATH", "HOME", "TMPDIR", "LANG", "LC_CTYPE", "TERM"}
    # CoreFoundation may add this even after env -i. Match the canonical UID
    # and two unsigned hexadecimal fields without trusting arbitrary text.
    key = "__CF_USER_TEXT_ENCODING"
    if key in os.environ:
        require(
            sys.platform == "darwin"
            and re.fullmatch(
                f"0x{os.geteuid():X}" + r"(?::0x(?:0|[1-9A-F][0-9A-F]{0,7})){2}",
                os.environ[key],
            )
        )
        allowed.add(key)
    require(set(os.environ) <= allowed)


def console():
    check_console_environment()
    require(
        os.getuid() == os.geteuid() != 0
        and os.stat("/dev/console").st_uid == os.getuid()
    )
    for fd, stream in enumerate((sys.stdin, sys.stdout, sys.stderr)):
        require(stream.fileno() == fd and stream.isatty() and os.isatty(fd))
        require(os.ttyname(fd) == os.ttyname(0) and os.tcgetpgrp(fd) == os.getpgrp())
    # getpass opens the controlling terminal independently of stdin.
    with open("/dev/tty", "rb", buffering=0) as tty:
        require(os.tcgetpgrp(tty.fileno()) == os.getpgrp())
    return directory(Path(pwd.getpwuid(os.getuid()).pw_dir) / "Orchestrail196")


def run(args):
    root = console()
    require(Path.cwd() == root)
    if len(args) == 2 and args[0] in {"stage", "compare", "rotate", "revoke", "step1"}:
        from m1_project import operate

        return operate(root, *args, getpass.getpass)
    require(args in (["upgrade"], ["rollback"]))
    from m1_window import maintenance

    return maintenance(root, args[0], getpass.getpass)


def main(args):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            warnings.simplefilter("error", getpass.GetPassWarning)
            ok = run(args) is True
    except BaseException:
        ok = False
    print("ok=true" if ok else "ok=false")
    return int(not ok)


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    raise SystemExit(main(sys.argv[1:]))
