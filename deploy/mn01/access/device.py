"""Single-device authorization. The workstation gets a comparison number, never the signing challenge."""

import base64
import hashlib
import secrets
import time
from fastapi.responses import HTMLResponse

COOKIE = "__Secure-ot196-presence"


class Device:
    def __init__(self, directory, origin):
        self.directory = directory
        self.origin = origin
        self.active = None
        self.reset()

    def reset(self):
        self.active = None
        for name in ("request", "approval"):
            (self.directory / name).unlink(missing_ok=True)

    def begin(self, challenge, request):
        if self.active:
            current, expires, binding = self.active
            if time.monotonic() < expires and not secrets.compare_digest(
                request.cookies.get(COOKIE, "").encode(), binding.encode()
            ):
                return HTMLResponse("另一项登录正在等待确认。请在三分钟后重试。", 409)
        self.reset()
        binding = secrets.token_urlsafe(32)
        self.active = challenge, time.monotonic() + 180, binding
        temp = self.directory / "next"
        temp.write_text(challenge)
        temp.replace(self.directory / "request")
        number = hashlib.sha256(challenge.encode()).hexdigest()[:12].upper()
        response = HTMLResponse(f"""<!doctype html><html lang="zh"><meta charset="utf-8">
        <meta name="referrer" content="same-origin"><title>Orchestrail · 本人确认</title>
        <h1>在 mn01 上确认本次登录</h1>
        <p>核对码 <strong>{number}</strong> · 3 分钟内有效</p>
        <p>本人在 mn01 上打开 Orchestrail196 目录中的 Confirm.command，核对地址与号码，再完成系统身份验证。</p>
        <p>仅限 mall-core 双仓演示工作区。此次确认不批准交付。若非本人发起，请关闭本页。</p>
        <form method="post" action="/device/confirm"><button>已在 mn01 确认，继续登录</button></form></html>""")
        response.set_cookie(
            COOKIE,
            binding,
            max_age=180,
            secure=True,
            httponly=True,
            samesite="strict",
            path="/device",
        )
        return response

    def install(self, app, verify):
        from fastapi import Request

        @app.post("/confirm")
        async def confirm(request: Request):
            if not self.active or request.headers.getlist("origin") != [self.origin]:
                return HTMLResponse("本次登录无效，请返回工作台重新登录。", 403)
            challenge, expires, binding = self.active
            if time.monotonic() >= expires or not secrets.compare_digest(
                request.cookies.get(COOKIE, "").encode(), binding.encode()
            ):
                return HTMLResponse("请求已失效，请返回工作台重新登录。", 403)
            proof = self.directory / "approval"
            if not proof.is_file():
                return HTMLResponse("尚未收到本机确认。请后退并在本人确认后重试。", 409)
            signed = base64.b64encode(proof.read_bytes()).decode()
            self.reset()
            result = verify(challenge, signed)
            result.delete_cookie(
                COOKIE, path="/device", secure=True, httponly=True, samesite="strict"
            )
            return result
