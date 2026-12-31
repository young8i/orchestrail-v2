"""The dedicated demo's opt-in, one-request HTTP transport. No credential handling."""

from contextlib import contextmanager
import hashlib
import ipaddress
import os
from pathlib import Path
import socket
import socketserver
import stat
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit

import engineer197 as launcher
from engineer197 import require
from orchestrail_v2.ai.drivers import engineer_trace as trace

# Digest of the deployment-approved native IPv4 authority including the explicit port.
# No provider URL, user-supplied proxy destination, credentials or headers in this file.
AUTHORITY = "f0f6daf773b93bbb90b6967edacf2b738986e7e9e3bd030d5ff95860f99691c1"
NGINX = Path("/opt/homebrew/bin/nginx")
NGINX_SHA = "5a6a958e3b3603bc23cc1e2d56af947206a59b58fc325914abdbc5e90d89b63d"
FLAG = b"197 SIMULATION mall-core/order-api mall-core/shop-web\n"
ROOT = Path(__file__).resolve().parents[3]
FLAG_PATH = ROOT / "run" / "model-http-197.enabled"


def enabled():
    try:
        launcher.safe_dir(FLAG_PATH.parent)
        meta = FLAG_PATH.lstat()
        return (
            stat.S_ISREG(meta.st_mode)
            and meta.st_uid == os.getuid()
            and meta.st_nlink == 1
            and stat.S_IMODE(meta.st_mode) == 0o600
            and meta.st_size == len(FLAG)
            and FLAG_PATH.read_bytes() == FLAG
        )
    except (OSError, ValueError):
        return False


def fixed_host(raw):
    require(enabled())
    return approved_host(raw)


def approved_host(raw):
    """Check the fixed native endpoint only. Does not authorize a transport."""
    try:
        endpoint = urlsplit(raw)
        port = endpoint.port
    except (ValueError, TypeError):
        raise ValueError from None
    require(
        endpoint.scheme == "http"
        and port == 80
        and endpoint.netloc == f"{endpoint.hostname}:80"
        and hashlib.sha256(endpoint.netloc.encode()).hexdigest() == AUTHORITY
        and not endpoint.query
        and not endpoint.fragment
        and raw.startswith("http://" + endpoint.netloc + "/")
        and not any(c.isspace() or ord(c) < 32 for c in raw)
        and endpoint.path.endswith("/v1")
    )
    host = ipaddress.IPv4Address(endpoint.hostname)
    require(host.is_private and not host.is_loopback)
    return str(host)


def verify_nginx():
    require(ROOT in (launcher.APP, launcher.APP / "candidate197"))
    launcher.safe_dir(ROOT)
    path = NGINX.resolve(strict=True)
    with path.open("rb") as source:
        require(
            path.is_relative_to("/opt/homebrew/Cellar/nginx")
            and not path.stat().st_mode & 0o022
            and hashlib.file_digest(source, "sha256").hexdigest() == NGINX_SHA
        )
    return path


def restrict(cmd, env, port):
    """Replace the isolated launcher's login tunnel with exactly one loopback port."""
    old = urlsplit(env.pop("HTTPS_PROXY"))
    require(old.hostname == "127.0.0.1" and 1024 <= port <= 65535)
    outbound = '(allow network-outbound (remote ip "localhost:{}"))'
    require(cmd[-2].count(outbound.format(old.port)) == 1)
    cmd[-2] = cmd[-2].replace(outbound.format(old.port), "")
    require("allow network-outbound" not in cmd[-2])
    cmd[-2] += "(deny network*)" + outbound.format(port)
    env["HTTP_PROXY"] = f"http://127.0.0.1:{port}"


def owns(pid, port, expected, state):
    if not pid:
        return False
    result = subprocess.run(
        [
            "/usr/sbin/lsof",
            "-nP",
            "-a",
            "-p",
            str(pid),
            f"-iTCP:{port}",
            "-sTCP:" + state,
            "-Fn",
        ],
        timeout=2,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin"},
    )
    return (
        result.returncode == 0
        and ("n" + expected).encode() in result.stdout.splitlines()
    )


class Permit(socketserver.StreamRequestHandler):
    """The internal subrequest contains only a client port. No model data or headers."""

    def handle(self):
        gate = self.server
        gate.count("CHECK")
        try:
            outcome = self.check()
        except Exception:
            outcome = "CHECK_ERROR"
        gate.count(outcome)
        allowed = outcome == "ALLOW"
        if allowed:
            gate.used = True
        status = b"204 No Content" if allowed else b"403 Forbidden"
        self.wfile.write(
            b"HTTP/1.1 "
            + status
            + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        )

    def check(self):
        self.connection.settimeout(2)
        source = None
        for _ in range(8):
            line = self.rfile.readline(128)
            if not line.strip():
                break
            if line.lower().startswith(b"x-client-port: "):
                source = int(line.split(b":", 1)[1])
        gate = self.server
        if not source or not 1 <= source <= 65535:
            return "INVALID_SOURCE"
        if gate.used:
            return "REPLAY"
        if not enabled():
            return "REVOKED"
        if not gate.valid():
            return "FENCE"
        if not owns(
            gate.pid,
            gate.port,
            f"127.0.0.1:{source}->127.0.0.1:{gate.port}",
            "ESTABLISHED",
        ):
            return "OWNER"
        return "ALLOW"


class Gate(socketserver.UnixStreamServer):
    used = False
    pid = None
    observer = None

    def count(self, category):
        if self.observer is not None:
            self.observer.count(category)

    def handle_error(self, request, client_address):
        pass

    def launched(self, child):
        self.pid = child.pid


def config(host, port, control):
    # Absolute-form request line and Host are checked independently. The pinned,
    # unmodified nginx handles HTTP_PROXY, without custom request header processing.
    ip = str(ipaddress.IPv4Address(host))
    pattern = ip.replace(".", "[.]")
    # Optional diagnostics contain one constant per request. Never log nginx's
    # default fields (client address, request line, headers, status etc.).
    audit = (
        "log_format fixed '$edge_class'; access_log events.count fixed;"
        if trace.active() is not None
        else "access_log off;"
    )
    return f"""daemon off;
master_process off;
error_log /dev/null crit;
pid nginx.pid;
events {{ worker_connections 32; }}
http {{
    {audit}
    client_body_temp_path body;
    proxy_temp_path proxy;
    fastcgi_temp_path fastcgi;
    uwsgi_temp_path uwsgi;
    scgi_temp_path scgi;
    client_max_body_size 1m;
    client_body_buffer_size 1m;
    keepalive_timeout 0;
    server {{
        listen 127.0.0.1:{port};
        server_name {ip};
        location = /_permit {{
            internal;
            proxy_pass_request_headers off;
            proxy_pass_request_body off;
            proxy_set_header Content-Length "";
            proxy_set_header X-Client-Port $remote_port;
            proxy_pass http://unix:{control}:/permit;
        }}
        location / {{
            set $edge_class EDGE_ROUTE;
            if ($request !~ "^POST http://{pattern}(:80)?/[^? ]*/v1/chat/completions HTTP/1[.]1$") {{ return 403; }}
            set $edge_class EDGE_HOST;
            if ($http_host !~ "^{pattern}(:80)?$") {{ return 403; }}
            if ($host != "{ip}") {{ return 403; }}
            set $edge_class EDGE_MATCH;
            auth_request /_permit;
            proxy_pass http://{ip}:80;
            proxy_http_version 1.1;
            proxy_set_header Connection close;
            proxy_set_header Proxy-Authorization "";
            proxy_set_header Proxy-Connection "";
            proxy_next_upstream off;
            proxy_pass_request_headers on;
            proxy_request_buffering off;
            proxy_buffering off;
            proxy_max_temp_file_size 0;
            proxy_ignore_headers X-Accel-Redirect X-Accel-Buffering;
            proxy_hide_header Location;
            proxy_hide_header Refresh;
            proxy_redirect off;
            proxy_intercept_errors on;
            error_page 300 301 302 303 305 307 308 =403 /_denied;
        }}
        location = /_denied {{ internal; set $edge_class EDGE_REDIRECT; return 403; }}
    }}
}}
"""


@contextmanager
def proxy(host, valid):
    require(
        enabled() and hashlib.sha256((host + ":80").encode()).hexdigest() == AUTHORITY
    )
    binary = verify_nginx()
    with tempfile.TemporaryDirectory(dir=launcher.APP) as tmp:
        path = Path(tmp)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        control = path / "permit.sock"
        conf = path / "nginx.conf"
        conf.write_text(config(host, port, control))
        with (
            Gate(str(control), Permit) as gate,
            subprocess.Popen(
                [str(binary), "-p", tmp + "/", "-c", "nginx.conf", "-e", "/dev/null"],
                cwd=path,
                env={"PATH": "/usr/bin:/bin", "HOME": tmp, "TMPDIR": tmp},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ) as server,
        ):
            gate.port = port
            gate.observer = trace.active()
            gate.valid = lambda: server.poll() is None and valid()
            thread = threading.Thread(
                target=gate.serve_forever, args=(0.05,), daemon=True
            )
            thread.start()
            try:
                deadline = time.monotonic() + 2
                while not (path / "nginx.pid").is_file():
                    require(server.poll() is None and time.monotonic() < deadline)
                    time.sleep(0.02)
                require(owns(server.pid, port, f"127.0.0.1:{port}", "LISTEN"))
                yield gate
            finally:
                gate.shutdown()
                thread.join(2)
                server.terminate()
                try:
                    server.wait(2)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
                if gate.observer is not None and (path / "events.count").is_file():
                    with (path / "events.count").open("rb") as stream:
                        for line in stream:
                            kind = line.strip().decode("ascii", "ignore")
                            gate.count(
                                kind if kind.startswith("EDGE_") else "EDGE_OTHER"
                            )
