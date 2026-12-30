"""Ephemeral headless Chromium, restricted to one local data-only page."""

import json
import os
import shutil
import tempfile
from importlib.metadata import version

import httpx
from ..diagnostics import PrivateDict
from ..runner.preview import same_origin
from playwright.sync_api import sync_playwright

from .port import Step, Observation


def channel():
    value = os.getenv("ORCHESTRAIL_BROWSER", "chrome")
    if value not in ("chrome", "chromium"):
        raise ValueError("unsupported chromium channel")
    return value


def available():
    try:
        if channel() == "chrome":
            return bool(
                shutil.which("google-chrome") or shutil.which("chrome.exe") or shutil.which("chrome")
                or os.access(
                    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                    os.X_OK,
                )
            )
        with sync_playwright() as pw:
            return os.access(pw.chromium.executable_path, os.X_OK)
    except Exception:
        return False


def probe(url):
    api = httpx.get(url + "/api/order", trust_env=False).raise_for_status().json()
    with tempfile.TemporaryDirectory() as home, sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel=channel(),
            headless=True,
            env=dict(
                PATH=os.environ["PATH"], HOME=home, TMPDIR=home, LANG="en_US.UTF-8"
            ),
        )
        try:
            page = browser.new_page(java_script_enabled=False, service_workers="block")
            page.route(
                "**/*",
                lambda r: r.continue_() if r.request.url == url + "/" else r.abort(),
            )
            page.goto(url, timeout=10000)
            actual = page.locator("output").text_content(timeout=3000)
            raw = json.dumps([api, actual, page.content()], ensure_ascii=False).encode()
            ok = api == {"status": "paid"} and actual == "paid"
            # Only pixels rendered from an allowlist cross the browser boundary.
            # Never photograph a form or arbitrary checkout text.
            clean = browser.new_page(
                java_script_enabled=False, viewport={"width": 640, "height": 240}
            )
            clean.set_content(
                "<h1>Order</h1><output>" + ("paid" if ok else "mismatch") + "</output>"
            )
            try:
                shot = clean.screenshot(timeout=5000)
            except Exception:
                shot = None
            return ok, raw, shot
        finally:
            browser.close()


def managed_probe(step):
    url = step.url + "/" + step.path
    with tempfile.TemporaryDirectory() as home, sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel=channel(), headless=True,
            args=["--disable-background-networking", "--disable-features=WebRtcHideLocalIpsWithMdns",
                  "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
            env=PrivateDict(PATH=os.defpath, HOME=home, TMPDIR=home, LANG="en_US.UTF-8"),
        )
        try:
            context = browser.new_context(service_workers="block", accept_downloads=False)

            def route(request):
                resource = request.request
                if (resource.method != "GET" or not same_origin(step.url, resource.url)
                        or resource.is_navigation_request() and resource.url != url):
                    return request.abort()
                return request.continue_(headers={"accept": "*/*"})

            context.route("**/*", route)
            context.route_web_socket("**/*", lambda ws: ws.close())
            page = context.new_page()
            response = page.goto(url, wait_until="networkidle", timeout=10000)
            ok = bool(response and response.ok and page.url == url)
            if step.expected:
                ok = ok and step.expected in page.locator("body").inner_text(timeout=3000)
            clean = browser.new_page(java_script_enabled=False, viewport={"width": 640, "height": 240})
            clean.set_content("<h1>Preview</h1><output>" + ("PASS" if ok else "FAIL") + "</output>")
            return Observation(ok, b"PASS" if ok else b"FAIL", clean.screenshot(timeout=5000), version("playwright"))
        finally:
            browser.close()


class PlaywrightRunner:
    def run(self, step: Step) -> Observation:
        from ..api import lab

        if step.managed:
            return managed_probe(step)
        return Observation(*lab.probe(step.url), version=version("playwright"))
