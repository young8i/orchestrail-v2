"""Ephemeral headless Chromium, restricted to one local data-only page."""

import json
import os
import shutil
import tempfile
from importlib.metadata import version

import httpx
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
                shutil.which("google-chrome")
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


class PlaywrightRunner:
    def run(self, step: Step) -> Observation:
        from ..api import lab

        return Observation(*lab.probe(step.url), version=version("playwright"))
