"""Data-only demo. Never execute a checkout or interpolate user input into a command."""

import hashlib
import json
import os
import re
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

import httpx
from minio import Minio
from playwright.sync_api import sync_playwright

FILES = {"order-api": "order.json", "shop-web": "index.html"}
TEMPLATE = Path(__file__).resolve().parents[3] / "sandbox_demo"
SENSITIVE = re.compile(
    r"\d{7,}|订单|手机号|地址|token|cookie|authorization|password|order[-_ ]?(id|no)|account|payment|bank|身份证",
    re.IGNORECASE,
)


def root():
    p = Path(os.getenv("ORCHESTRAIL_LAB", Path.home() / ".orchestrail-lab"))
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    return p.resolve()


def git(path, *args):
    return subprocess.check_output(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "user.name=Lab",
            "-c",
            "user.email=lab@localhost",
            *args,
        ],
        cwd=path,
        env={
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_OPTIONAL_LOCKS": "0",
        },
        text=True,
        stderr=subprocess.PIPE,
    ).strip()


def tree(run, key):
    if key not in FILES or not re.fullmatch("[a-f0-9]{32}", run):
        raise ValueError("invalid workspace")
    p = root() / run / key
    base = p.with_name(key + ".base")
    if any(
        part.is_symlink()
        for part in (
            p,
            p.parent,
            p / FILES[key],
            p / ".git",
            base,
            base / ".git",
            base / FILES[key],
        )
    ):
        raise ValueError("invalid workspace")
    if p.exists():
        marker = p / ".git"
        dest = base / ".git" / "worktrees" / key
        if (
            not marker.is_file()
            or marker.read_text().strip() != "gitdir: " + str(dest)
            or dest.resolve() != dest
        ):
            raise ValueError("unexpected worktree path")
    return p


def prepare(run, key, already_paid=False):
    p = tree(run, key)
    base = p.with_name(key + ".base")
    if not p.exists():
        base.mkdir(parents=True, exist_ok=True)
        git(base, "init", "-b", "main")
        template = (TEMPLATE / key / FILES[key]).read_bytes()
        (base / FILES[key]).write_bytes(
            template.replace(b"pending", b"paid") if already_paid else template
        )
        git(base, "add", ".")
        git(base, "commit", "--allow-empty", "-m", "template")
        git(base, "worktree", "add", "--detach", str(p), "main")
    if git(p, "remote"):
        raise ValueError("remote forbidden")
    return p


def commit(p):
    git(p, "add", "-A")
    if git(p, "status", "--porcelain"):
        git(p, "commit", "-m", "sandbox change")
    return git(p, "rev-parse", "HEAD")


def snapshot(run, keys):
    result = {}
    for key in keys:
        p = tree(run, key)
        if (
            (p.with_name(key + ".base") / ".git" / "worktrees" / key / "index.lock").exists()
            or git(p, "remote")
            or git(p, "status", "--porcelain", "--ignored")
        ):
            raise ValueError("workspace drift")
        result[key] = git(p, "rev-parse", "HEAD")
    return result


def workspace_hash(run, keys):
    values = []
    for key in sorted(keys):
        p = tree(run, key)
        values.append((key, git(p, "rev-parse", "HEAD"), git(p, "status", "--porcelain")))
        for f in sorted(p.rglob("*")):
            if f.name != ".git" and f.is_file() and not f.is_symlink():
                values.append((str(f.relative_to(p)), digest(f.read_bytes())))
    return digest(json.dumps(values).encode())


def matches(run, commits):
    try:
        return snapshot(run, commits) == commits
    except (OSError, ValueError, subprocess.CalledProcessError):
        return False


def blob(bucket, key, data=None, *, delete=False):
    if not re.fullmatch("[a-f0-9]{32}", key) or bucket not in (
        "evidence-clean",
        "evidence-quarantine",
    ):
        raise ValueError("invalid object")
    if endpoint := os.getenv("ORCHESTRAIL_MINIO"):
        client = Minio(
            endpoint,
            access_key=os.environ["MINIO_ACCESS_KEY"],
            secret_key=os.environ["MINIO_SECRET_KEY"],
            secure=True,
        )
        if delete:
            return client.remove_object(bucket, key)
        if data is not None:
            client.put_object(bucket, key, BytesIO(data), len(data))
            return
        response = client.get_object(bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()
    folder = root() / bucket
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or (folder / key).is_symlink():
        raise ValueError("invalid bucket")
    if delete:
        return (folder / key).unlink(missing_ok=True)
    if data is None:
        return (folder / key).read_bytes()
    with (folder / key).open("xb") as f:
        f.write(data)


SERVERS = {}


@contextmanager
def serve(lease, files):
    if image := os.getenv("ORCHESTRAIL_DOCKER_IMAGE"):
        with docker_service(files, image) as url:
            yield url
        return

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in files:
                return self.send_error(404)
            self.send_response(200)
            self.send_header(
                "Content-Type", "application/json" if self.path == "/api/order" else "text/html"
            )
            self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
            self.end_headers()
            self.wfile.write(files[self.path])

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        SERVERS[lease] = url
        try:
            yield url
        finally:
            SERVERS.pop(lease, None)
            server.shutdown()


def probe(url):
    api = httpx.get(url + "/api/order", trust_env=False).raise_for_status().json()
    if os.getenv("ORCHESTRAIL_BROWSER") == "ego":
        return ego_probe(url, api)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("ORCHESTRAIL_BROWSER", "chrome"))
        page = browser.new_page(java_script_enabled=False)
        page.route(
            "**/*",
            lambda route: route.continue_() if route.request.url == url + "/" else route.abort(),
        )
        page.goto(url)
        actual = page.locator("output").text_content(timeout=3000)
        raw = json.dumps([api, actual], ensure_ascii=False).encode()
        ok = api == {"status": "paid"} and actual == "paid"
        # Only capture a reconstructed allowlisted result, never arbitrary checkout pixels.
        clean = browser.new_page()
        clean.set_content("<h1>Order</h1><output>" + ("paid" if ok else "mismatch") + "</output>")
        try:
            trusted = (
                (TEMPLATE / "shop-web" / "index.html")
                .read_text()
                .strip()
                .replace("pending", "paid")
            )
            shot = (
                page.screenshot()
                if ok and httpx.get(url + "/", trust_env=False).text.strip() == trusted
                else clean.screenshot()
            )
        except Exception:
            shot = None
        browser.close()
        return ok, raw, shot


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ego_probe(url, api):
    """Run only our reviewed, static template in the desktop browser."""
    import tempfile
    from uuid import uuid4

    name = "Orchestrail " + uuid4().hex
    html = httpx.get(url + "/", trust_env=False).raise_for_status().content
    template = (TEMPLATE / "shop-web" / "index.html").read_bytes().strip()
    if html not in (template, template.replace(b"pending", b"paid")):
        raise ValueError("untrusted desktop page")

    def run(script):
        return subprocess.run(
            ["ego-browser", "nodejs"],
            input=script,
            text=True,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=45,
        ).stdout

    with tempfile.TemporaryDirectory() as tmp:
        shot = Path(tmp) / "result.png"
        result = run(f"""
const task=await createTaskSpace({json.dumps(name)});
const page=task.page("p1");
await page.goto({json.dumps(url + "/")});
const value=await page.evaluate(()=>document.querySelector("output").textContent);
console.log("STATUS:"+value);
await page.screenshot({{path:{json.dumps(str(shot))}}});
""")
        if "STATUS:" not in result:
            raise RuntimeError("browser unavailable")
        run(f"const task=await useTaskSpace({json.dumps(name)});await task.finish({{keep:[]}});")
        actual = "paid" if "STATUS:paid" in result else "pending"
        return (
            api == {"status": "paid"} and actual == "paid",
            json.dumps([api, actual], ensure_ascii=False).encode(),
            shot.read_bytes() if shot.exists() else None,
        )


@contextmanager
def docker_service(files, image):
    """Opt-in. Require a preloaded image ID and the local Unix socket."""
    from uuid import uuid4
    import time
    import tempfile

    if not re.fullmatch("sha256:[0-9a-f]{64}", image):
        raise ValueError("expected a local image digest")
    name = "orchestrail-" + uuid4().hex

    def docker(*args):
        return subprocess.check_output(
            ["docker", "--host", "unix:///var/run/docker.sock", *args],
            text=True,
            timeout=30,
            stderr=subprocess.PIPE,
        ).strip()

    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder)
        target.chmod(0o755)
        for key, file in {"/": "index.html", "/api/order": "order.json"}.items():
            (target / file).write_bytes(files[key])
        (target / "server.py").write_bytes((TEMPLATE / "server.py").read_bytes())
        docker("network", "create", "--internal", name)
        try:
            cid = docker(
                "run",
                "--pull=never",
                "--detach",
                "--read-only",
                "--user",
                "65534:65534",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--memory=128m",
                "--pids-limit=32",
                "--network",
                name,
                "--publish",
                "127.0.0.1::8080",
                "--volume",
                folder + ":/data:ro",
                "--entrypoint",
                "python",
                image,
                "-IB",
                "/data/server.py",
            )
            try:
                address = docker("port", cid, "8080/tcp")
                if not re.fullmatch(r"127\.0\.0\.1:\d+", address):
                    raise ValueError("non-loopback binding")
                url = "http://" + address
                for _ in range(40):
                    try:
                        httpx.get(url + "/api/order", trust_env=False, timeout=1).raise_for_status()
                        break
                    except httpx.HTTPError:
                        time.sleep(0.1)
                else:
                    raise TimeoutError()
                yield url
            finally:
                docker("rm", "-f", cid)
        finally:
            docker("network", "rm", name)
