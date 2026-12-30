"""A lease selects a server, never a caller-supplied URL or forwarding headers."""

import atexit
import mimetypes
from contextlib import closing
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import httpx

from ..api.errors import fail
from ..diagnostics import private_requests
from ..workspace.platform import relative
from .output import LIMIT, sensitive

SERVICES = {}
LOCK = threading.Lock()
CSP = (
    "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self'; "
    "font-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
    "form-action 'none'; object-src 'none'; worker-src 'none'; sandbox allow-scripts"
)


def valid(path):
    if not isinstance(path, str) or len(path) > 1024:
        return False
    if not path:
        return True
    try:
        parts = relative(path.removesuffix("/"))
        return all(not p.startswith(".") and re.fullmatch(r"[\w.@+-]+", p) for p in parts)
    except ValueError:
        return False


def mime(path):
    if not path or path.endswith("/") or path.endswith(".html"):
        return "text/html"
    typ = mimetypes.guess_type(path)[0]
    if typ in (
        "application/javascript",
        "text/javascript",
        "text/css",
        "application/json",
        "text/plain",
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "font/woff2",
    ):
        return typ
    return "application/json" if path.startswith("api/") else "text/plain"


def same_origin(url, target):
    try:
        link = urlsplit(target)
        return bool(
            re.fullmatch(r"http://127\.0\.0\.1:[1-9]\d{2,4}", url)
            and link.scheme + "://" + link.netloc == url
            and not link.fragment
            and not link.query
            and valid(link.path[1:])
            and link.path.startswith("/")
        )
    except ValueError:
        return False


def fetch(port, path):
    if not valid(path) or type(port) is not int or not 1024 <= port <= 65535:
        fail(404)
    url = f"http://127.0.0.1:{port}/{path}"
    try:
        with (
            private_requests(),
            httpx.Client(trust_env=False, follow_redirects=False, timeout=3) as client,
        ):
            # Explicit Request avoids client cookies, auth and inbound request headers.
            with closing(client.send(httpx.Request("GET", url), stream=True)) as response:
                return checked(response, path)
    except (OSError, httpx.HTTPError):
        fail(404)


def checked(response, path):
    if (
        response.status_code != 200
        or response.headers.get("content-encoding", "identity") != "identity"
    ):
        fail(404)
    data = bytearray()
    for chunk in response.iter_raw():
        if len(data) + len(chunk) > LIMIT:
            fail(404)
        data.extend(chunk)
    return check_content(bytes(data), path)


def check_content(data, path):
    binary = mime(path).startswith(("image/", "font/"))
    try:
        text = data.decode("utf-8", "replace" if binary else "strict")
    except UnicodeError:
        fail(404)
    if sensitive(text.replace("\x00", "").replace("\x1b", "") if binary else text):
        fail(422, "QUARANTINE_EVIDENCE_BLOCKED")
    return data


class Service:
    def __init__(self, process, run, digest):
        self.process, self.run, self.digest = process, run, digest
        self.expires = time.monotonic() + 86400
        self.timer = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if (
                    not self.path.startswith("/")
                    or self.headers.get("Host") != self.server.authority
                ):
                    return self.send_error(404)
                try:
                    path = self.path[1:]
                    raw = outer.read(run, digest, path)
                except Exception:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Type", mime(path))
                self.send_header(
                    "Content-Security-Policy", CSP.replace("; sandbox allow-scripts", "")
                )
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        self.proxy = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.proxy.authority = f"127.0.0.1:{self.proxy.server_port}"
        self.url = "http://" + self.proxy.authority
        threading.Thread(target=self.proxy.serve_forever, args=(0.05,), daemon=True).start()

    def read(self, run, digest, path):
        if (
            self.process.process.poll() is not None
            or self.process.output.quarantined
            or self.run != run
            or self.digest != digest
            or time.monotonic() >= self.expires
        ):
            fail(404)
        return fetch(self.process.port, path)

    def close(self):
        if self.timer:
            self.timer.cancel()
        self.proxy.shutdown()
        self.proxy.server_close()
        self.process.stop()


def attach(lease, process, run, digest, *, session=None):
    with LOCK:
        if lease in SERVICES:
            process.stop()
            fail(404)
        try:
            server = Service(process, run, digest)
        except BaseException:
            process.stop()
            raise
        if session is not None:
            from sqlalchemy import event

            event.listen(session, "after_rollback", lambda _: release(lease), once=True)
        SERVICES[lease] = server
        server.timer = threading.Timer(86400, release, args=(lease,))
        server.timer.daemon = True
        server.timer.start()
        return server


def release(lease):
    with LOCK:
        server = SERVICES.pop(lease, None)
    if server:
        server.close()


@atexit.register
def close_owned_services():
    with LOCK:
        keys = list(SERVICES)
    for key in keys:
        release(key)


def reap(db):
    from ..persistence import models as m
    from ..api.control import expired

    with LOCK:
        keys = list(SERVICES)
    for key in keys:
        lease = db.get(m.TestServiceLeaseRow, key)
        if lease and (lease.status not in ("READY", "HANDOFF") or expired(lease.expires_at)):
            release(key)
