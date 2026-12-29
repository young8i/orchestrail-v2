"""mn01 interactive Engineer login. The wrapper never handles login output."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import resource
import selectors
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading

ACCOUNT = Path(pwd.getpwuid(os.getuid()).pw_dir)
APP = ACCOUNT / "Orchestrail196"
INSTANCE = APP / "model-197"
CLI = ACCOUNT / ".engineer/bin/engineer"
CLI_SHA = "a979f21ba900cb02886de7ddcb29d453f1a465a0280bbd1fae6b4176816c342c"
OFFICIAL = "engineer.msuncloud.cn"
POLICY = {
    "agent": {k: {"disable": True} for k in ("title", "summary", "compaction")},
    "compaction": {"auto": False, "prune": False},
    "plugin": [],
    "mcp": {},
    "memory": {"enabled": False},
    "hooks": {"enabled": False},
    "chromeDefaultEnabled": False,
    "browserDefaultEnabled": False,
    "permission": {"*": "deny"},
    "tools": {"*": False},
    "autoupdate": False,
}


def require(ok):
    if not ok:
        raise ValueError


def safe_dir(path):
    require(
        path.resolve() == path
        and path.is_dir()
        and path.stat().st_uid == os.getuid()
        and not path.stat().st_mode & 0o077
    )


def check_install():
    safe_dir(APP)
    require(
        CLI.is_file()
        and CLI.resolve() == CLI
        and CLI.stat().st_uid == os.getuid()
        and not CLI.stat().st_mode & 0o022
        and os.access(CLI, os.X_OK)
    )
    with CLI.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == CLI_SHA)


class Tunnel(socketserver.BaseRequestHandler):
    """One allowed destination. Only parse the CONNECT preamble, never terminate TLS."""

    def handle(self):
        client = self.request
        client.settimeout(8)
        # No HTTP proxy credentials, URL forwarding, redirects or dynamic destinations.
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            b = client.recv(1)
            if not b or len(head) >= 4096:
                return
            head += b
        if head.split(b"\r\n", 1)[0] != f"CONNECT {OFFICIAL}:443 HTTP/1.1".encode():
            return
        with (
            socket.create_connection((OFFICIAL, 443), timeout=8) as remote,
            selectors.DefaultSelector() as sel,
        ):
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            sel.register(client, selectors.EVENT_READ, remote)
            sel.register(remote, selectors.EVENT_READ, client)
            while not self.server.closed.is_set():
                for key, _ in sel.select(0.25):
                    data = key.fileobj.recv(65536)
                    if not data:
                        return
                    key.data.sendall(data)


class Listener(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


@contextmanager
def tunnel():
    with Listener(("127.0.0.1", 0), Tunnel) as listener:
        listener.closed = threading.Event()
        thread = threading.Thread(
            target=listener.serve_forever, args=(0.1,), daemon=True
        )
        thread.start()
        try:
            yield listener.server_address[1]
        finally:
            listener.closed.set()
            listener.shutdown()
            thread.join(2)


@contextmanager
def isolated(base):
    safe_dir(base)
    with (base / "active.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for part in (
            "home",
            "config",
            "state",
            "cache",
            "data",
            "data/engineer",
            "data/engineer/log",
            "work",
        ):
            path = base / part
            path.mkdir(mode=0o700, exist_ok=True)
            safe_dir(path)
        with tempfile.TemporaryDirectory(dir=base / "work") as temp, tunnel() as port:
            cwd = Path(temp)
            policy = cwd / "engineer.json"
            policy.write_text(json.dumps(POLICY))
            env = dict(
                PATH="/usr/bin:/bin",
                HOME=str(base / "home"),
                TMPDIR=temp,
                LANG="en_US.UTF-8",
                TERM="xterm-256color",
                GIT_ALLOW_PROTOCOL="",
                ENGINEER_DISABLE_MEMORY="1",
                ENGINEER_DISABLE_AUTOUPDATE="1",
                ENGINEER_CONFIG=str(policy),
                HTTPS_PROXY=f"http://127.0.0.1:{port}",
            )
            for k in ("DATA", "CONFIG", "STATE", "CACHE"):
                env[f"XDG_{k}_HOME"] = str(base / k.lower())
            rules = f"""(version 1)(allow default)(deny network*)
                (allow network-outbound (remote ip "localhost:{port}"))
                (allow network-bind network-inbound (local ip "localhost:*"))
                (deny process-exec process-fork)(allow process-exec (literal (param "BIN")))
                (deny file-read* (subpath "/Users")(subpath "/private")(subpath "/Volumes")
                  (subpath "/opt")(subpath "/Library")(subpath "/Applications")
                  (subpath "/Network")(subpath "/usr/local"))
                (deny file-write*)(allow file-read* (literal (param "BIN")))
                (allow file-read* file-write* (subpath (param "DIR")))
                (deny file-write* (subpath (param "LOG")))"""
            cmd = [
                "/usr/bin/sandbox-exec",
                "-D",
                f"BIN={CLI}",
                "-D",
                f"DIR={base}",
                "-D",
                f"LOG={base}/data/engineer/log",
                "-p",
                rules,
                str(CLI),
            ]
            yield cmd, dict(env=env, cwd=cwd, stderr=subprocess.DEVNULL)


OPTIONS = ["--no-chrome", "--print-logs", "--log-level", "ERROR"]


def verify():
    """Public metadata only. Never touch the owner's application identity."""
    with tempfile.TemporaryDirectory(dir=APP) as tmp:
        base = Path(tmp)
        with isolated(base) as (cmd, opts):

            def help_only(*args):
                return subprocess.check_output(
                    [*cmd, *args, *OPTIONS],
                    **opts,
                    stdin=subprocess.DEVNULL,
                    timeout=12,
                ).decode()

            require(help_only("--version").strip() == "1.9.6")
            require("engineer auth login" in help_only("auth", "login", "--help"))
            paths = help_only("debug", "paths")
            require(
                all(
                    str(base / k) in paths
                    for k in ("home", "data", "config", "state", "cache")
                )
            )
            resolved = json.loads(help_only("debug", "config"))
            require(
                all(resolved.get(k) == v for k, v in POLICY.items() if k != "agent")
            )
            require(not any((base / "data/engineer/log").iterdir()))
            import httpx

            with httpx.Client(
                proxy=opts["env"]["HTTPS_PROXY"], trust_env=False, timeout=8
            ) as client:
                require(client.get("https://" + OFFICIAL + "/docs/").status_code == 200)
    print("1.9.6 · login help · private paths · policy · no log · official HTTPS OK")


def local():
    return (
        os.getuid() == os.stat("/dev/console").st_uid
        and all(os.isatty(fd) for fd in (0, 1, 2))
        and len({os.ttyname(fd) for fd in (0, 1, 2)}) == 1
        and os.environ.get("TERM_PROGRAM") in ("Apple_Terminal", "iTerm.app")
        and not any(
            os.environ.get(k) for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")
        )
    )


def login():
    require(local() and Path.cwd() == APP)
    safe_dir(INSTANCE)
    print("事项 197 · 仅为 Orchestrail196 独立实例登录 Engineer，不是网页登录。")
    print(
        "请关闭录屏及终端记录。仅本人在本机按官方页面提示用钉钉扫码，勿转发任何链接或码。"
    )
    if input("按回车开始，其他输入取消。"):
        return
    with isolated(INSTANCE) as (cmd, opts):
        # Direct terminal I/O. Do not capture, inspect, copy or log stdout.
        sys.stdout.write("\033[?1049h\033[2J\033[H")
        sys.stdout.flush()
        try:
            rc = subprocess.run(
                [*cmd, "auth", "login", *OPTIONS], **opts, timeout=360
            ).returncode
            if rc == 0:
                input(
                    "\n请先核对上方官方登录结果。回车关闭；仅退出码不能证明登录成功。"
                )
        finally:
            sys.stdout.write("\033[2J\033[H\033[?1049l")
            sys.stdout.flush()
        print(
            "官方流程已结束。仅告知是否明确登录成功，不要传递认证信息。"
            if rc == 0
            else "未完成。请停止操作，只反馈失败阶段。"
        )


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        check_install()
        if sys.argv[1:] == ["--verify"]:
            verify()
        elif not sys.argv[1:]:
            login()
        else:
            raise ValueError
    except (Exception, KeyboardInterrupt):
        print("独立登录未完成。仅在 mn01 本机 Terminal 中打开，请勿转发认证内容。")
        raise SystemExit(1)
