"""A strict output surface for every M-1 module, including child process failures."""

import ast
import getpass
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
from types import SimpleNamespace
import warnings

import pytest

from test_secret_redaction_guard import python_hits

ACCESS = Path(__file__).resolve().parents[1] / "deploy/mn01/access"
MODULES = sorted(ACCESS.glob("m1*.py"))


@pytest.mark.parametrize("path", MODULES, ids=lambda path: path.stem)
def test_no_diagnostic_sinks_or_raw_child_output(path):
    source = path.read_text()
    assert not python_hits(source)
    for call in (
        node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)
    ):
        name = getattr(call.func, "attr", getattr(call.func, "id", None))
        assert name not in {
            "warn",
            "warning",
            "error",
            "info",
            "exception",
            "debug",
            "critical",
            "log",
            "print_exc",
            "format_exc",
            "print_exception",
            "pprint",
            "input",
            "system",
            "check_output",
            "check_call",
            "Popen",
            "echo",
            "copy_to_clipboard",
            "paste",
        }
        if name == "print":
            assert path.name == "m1.py"
            assert ast.unparse(call) == "print('ok=true' if ok else 'ok=false')"
        if name in {"write", "writelines"} and isinstance(call.func, ast.Attribute):
            assert ast.unparse(call.func.value) in {"file", "out"}
        if name == "run_child":
            fields = {item.arg: ast.unparse(item.value) for item in call.keywords}
            assert fields["capture_output"] == "True" and fields["shell"] == "False"
            assert {"timeout", "env"} <= fields.keys()
        if path.name == "m1_step.py":
            assert name not in {
                "post",
                "patch",
                "put",
                "delete",
                "perform",
                "check",
                "gitlab",
                "report",
                "run_child",
                "execute",
                "send",
                "seed",
                "request",
            }


@pytest.fixture
def commands(monkeypatch):
    monkeypatch.syspath_prepend(str(ACCESS))
    import m1

    return m1


CF_ENCODING = "__CF_USER_TEXT_ENCODING"
SYNTHETIC_ENCODING = "0xA27:0x19:0x0"


@pytest.mark.parametrize(
    "platform, value, extra, accepted",
    [
        ("darwin", None, None, True),
        ("linux", None, None, True),
        ("darwin", SYNTHETIC_ENCODING, None, True),
        ("darwin", "0xA27:0x0:0xAB", None, True),
        ("linux", SYNTHETIC_ENCODING, None, False),
        ("darwin", "0xA28:0x19:0x0", None, False),
        ("darwin", "0x0A27:0x19:0x0", None, False),
        ("darwin", "0xa27:0x19:0x0", None, False),
        ("darwin", "0xA27:0x00:0x0", None, False),
        ("darwin", "0xA27:0x100000000:0x0", None, False),
        ("darwin", "0xA27:0x0:0xG", None, False),
        ("darwin", "0xA27:0x0", None, False),
        ("darwin", "0xA27:0x0:0x0:0x0", None, False),
        ("darwin", SYNTHETIC_ENCODING + "\n", None, False),
        ("darwin", "", None, False),
        ("darwin", SYNTHETIC_ENCODING, "SSH_CONNECTION", False),
        ("darwin", SYNTHETIC_ENCODING, "SSH_TTY", False),
        ("darwin", SYNTHETIC_ENCODING, "UNLISTED", False),
        ("darwin", SYNTHETIC_ENCODING, "GITLAB_TOKEN", False),
    ],
)
def test_console_environment_scope(
    commands, monkeypatch, capsys, caplog, platform, value, extra, accepted
):
    env = {"PATH": "/usr/bin:/bin"}
    if value is not None:
        env[CF_ENCODING] = value
    if extra:
        env[extra] = secrets.token_urlsafe(32)
    expected = env.copy()
    with monkeypatch.context() as patch:
        patch.setattr(os, "environ", env)
        patch.setattr(os, "geteuid", lambda: 0xA27)
        patch.setattr(
            commands,
            "sys",
            SimpleNamespace(
                flags=SimpleNamespace(isolated=True),
                dont_write_bytecode=True,
                platform=platform,
            ),
        )
        if accepted:
            commands.check_console_environment()
        else:
            with pytest.raises(ValueError, match="^invalid private installation$"):
                commands.check_console_environment()
            assert commands.main([]) == 1
    out, err = capsys.readouterr()
    assert env == expected and not err and not caplog.text
    assert out == ("" if accepted else "ok=false\n")


def test_console_environment_from_empty_process(tmp_path):
    # Let the OS populate its own process metadata. Never echo the value.
    probe = (
        "import sys; sys.path.insert(0,sys.argv[1]); "
        "import m1; m1.check_console_environment()"
    )
    result = subprocess.run(
        [sys.executable, "-IB", "-c", probe, str(ACCESS)],
        cwd=tmp_path,
        env=dict(
            HOME=str(tmp_path),
            PATH="/usr/bin:/bin",
            TMPDIR=str(tmp_path),
            LANG="en_US.UTF-8",
        ),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0 and not result.stdout and not result.stderr


@pytest.mark.parametrize("index", [0, 1, 2])
def test_each_stream_must_be_foreground_tty(commands, monkeypatch, index):
    m1 = commands
    with monkeypatch.context() as patch:
        patch.setattr(m1, "clean_environment", lambda: None)
        patch.setattr(m1.os, "environ", {})
        patch.setattr(m1.sys, "flags", SimpleNamespace(isolated=True))
        patch.setattr(m1.sys, "dont_write_bytecode", True)
        patch.setattr(m1.os, "stat", lambda _: SimpleNamespace(st_uid=os.getuid()))
        for fd, name in enumerate(("stdin", "stdout", "stderr")):
            patch.setattr(
                m1.sys,
                name,
                SimpleNamespace(fileno=lambda value=fd: value, isatty=lambda: True),
            )
        visited = []

        def tty(fd):
            visited.append(fd)
            return fd != index

        patch.setattr(m1.os, "isatty", tty)
        patch.setattr(m1.os, "ttyname", lambda _: "/dev/synthetic")
        patch.setattr(m1.os, "tcgetpgrp", lambda _: os.getpgrp())
        with pytest.raises(ValueError):
            m1.console()
    assert visited == list(range(index + 1))


@pytest.mark.parametrize(
    "mode", ["normal", "pipe", "ssh", "environment", "argument", "stdin"]
)
def test_no_input_channel_or_echo(tmp_path, mode):
    sentinel = secrets.token_urlsafe(32)
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    args = [sys.executable]
    if mode != "normal":
        args.append("-IB")
    args.extend([str(ACCESS / "m1.py"), "stage", "synthetic"])
    if mode in ("ssh", "environment"):
        env["SSH_CONNECTION" if mode == "ssh" else "GITLAB_TOKEN"] = sentinel
    if mode == "argument":
        args.append(sentinel)
    result = subprocess.run(
        args,
        cwd=tmp_path,
        input=sentinel.encode(),
        capture_output=True,
        timeout=10,
        env=env,
    )
    assert (result.returncode, result.stdout, result.stderr) == (1, b"ok=false\n", b"")


@pytest.mark.parametrize("path", MODULES, ids=lambda path: path.stem)
@pytest.mark.parametrize("success", [True, False])
def test_dynamic_sentinel_boundary(
    commands, capsys, caplog, monkeypatch, path, success, tmp_path
):
    import importlib
    import m1_audit
    import m1_files
    import m1_health
    import m1_migrate
    import m1_project
    import m1_step
    import m1_pg
    import m1_release
    import m1_window
    from orchestrail_v2.diagnostics import PrivateDict

    m1 = commands
    module = importlib.import_module(path.stem)
    sentinel = secrets.token_urlsafe(36)
    child = subprocess.CompletedProcess(
        ["hidden", sentinel],
        0 if success else 3,
        stdout=sentinel.encode(),
        stderr=sentinel.encode(),
    )
    payload = PrivateDict(users={sentinel: 7}, observer=sentinel)
    visited = []

    def invoke(args):
        visited.append(True)
        assert sentinel not in repr(payload)
        if module is m1_pg:
            monkeypatch.setattr(module, "run_child", lambda *a, **kw: child)
            module.binary(["pg_dump"])
        elif module is m1_release:
            monkeypatch.setattr(module, "run_child", lambda *a, **kw: child)
            if success:
                child.stdout = b""
            module.check_health(SimpleNamespace(root=Path("/"), drill=True, port=55555))
        elif module is m1_window:
            monkeypatch.setattr(module, "run_child", lambda *a, **kw: child)
            module.launch("print-disabled")
        elif module is m1_files:
            tmp_path.chmod(0o700)
            target = tmp_path.resolve() / "owner-only"
            module.write(target, sentinel.encode())
            if not success:
                module.write(target, sentinel.encode())
        elif module is m1_audit:
            result = (240, "NO") if success else (sentinel, sentinel)
            db = SimpleNamespace(
                exec_driver_sql=lambda _: SimpleNamespace(one=lambda: result)
            )
            module.width(db, 240)
        elif module is m1_migrate:
            rows = [{"repo_key": sentinel}] if success else None
            import json

            raw = json.dumps(rows) if success else sentinel
            db = SimpleNamespace(
                exec_driver_sql=lambda _: SimpleNamespace(scalar_one=lambda: raw)
            )
            module.demo(db)
        elif module is m1_project:
            module.number("7" if success else "bad" + sentinel)
        elif module is m1_step:
            if success:
                module.WindowExpired(sentinel)
            else:
                module.deadline(sentinel)
        elif module is m1_health:
            module.offline("os.stat" if success else "socket.connect", [sentinel])
        elif module is m1:
            if success:
                return True
        else:
            pytest.fail("uncovered M-1 module")
        if not success:
            raise subprocess.CalledProcessError(3, sentinel, child.stdout, child.stderr)
        return True

    monkeypatch.setattr(m1, "run", invoke)
    with caplog.at_level(logging.DEBUG):
        assert m1.main(["stage", "fixture"]) == int(not success)
    assert visited == [True]
    out, err = capsys.readouterr()
    assert (
        out == ("ok=true\n" if success else "ok=false\n")
        and not err
        and not caplog.text
    )


def test_getpass_warning_stops_before_fallback(commands, monkeypatch, capsys):
    fallback = []

    def cannot_hide(args):
        warnings.warn(secrets.token_urlsafe(), getpass.GetPassWarning)
        fallback.append(True)
        return True

    monkeypatch.setattr(commands, "run", cannot_hide)
    assert commands.main(["stage", "synthetic"]) == 1
    assert not fallback and capsys.readouterr() == ("ok=false\n", "")
