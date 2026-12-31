"""The workstation gets a comparison number, never the signing challenge."""

import base64
import hashlib
import os
from pathlib import Path
import tempfile
import secrets
import time
from fastapi.responses import HTMLResponse

COOKIE = "__Secure-ot196-presence"
ROLES = {"security196": "INDEPENDENT_SECURITY", "audit196": "AUDITOR", "ops196": "OPS"}


def registered(directory):
    """Deployment-owned public keys only. An identity can never share the developer key."""
    import injection
    from cryptography.hazmat.primitives.asymmetric import ec

    path = directory / "infra/identities"
    if not path.exists():
        return {}
    injection.directory(directory / "infra")
    entries = injection.names(path)
    injection.require(entries <= {user + ".pub" for user in ROLES})
    result = {}
    for name in sorted(entries):
        data = injection.private_bytes(path / name)
        injection.require(len(data) == 65 and data[0] == 4)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), data)
        injection.require(data not in result)
        user = name.removesuffix(".pub")
        result[data] = (user, ROLES[user])
    return result


class Device:
    def __init__(self, directory, origin):
        self.directory = directory
        self.origin = origin
        self.registrations = registered(directory)
        self.business = os.path.lexists(directory / "infra/principals")
        if self.business:
            from m2_registry import principals

            self.enrolled = principals(directory)
            for row in self.enrolled.values():
                self.registrations[bytes.fromhex(row["point"])] = (
                    row["subject"], row["role"], row["org"]
                )
        self.active = None
        self.reset()

    def principal(self, challenge, signature, default):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        import injection

        # Device enrollment is local and distinct. No role selector in the request.
        owner = self.directory / "device.pub"
        point = injection.private_bytes(owner) if self.registrations else owner.read_bytes()
        injection.require(len(point) == 65 and point[0] == 4 and point not in self.registrations)
        for key, principal in {point: default, **self.registrations}.items():
            public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
            try:
                public.verify(signature, challenge, ec.ECDSA(hashes.SHA256()))
            except InvalidSignature:
                continue
            if len(principal) == 3:
                from m2_registry import principals

                # Reconfirm the actor as well as subject, org and role before signing.
                current = principals(self.directory)
                injection.require(any(
                    bytes.fromhex(row["point"]) == key and current.get(actor) == row
                    for actor, row in self.enrolled.items()
                ))
            return principal
        raise InvalidSignature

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
        # Never truncate a predictable name or depend on the launcher's umask.
        fd, name = tempfile.mkstemp(dir=self.directory, prefix=".request-")
        temp = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(challenge.encode())
                stream.flush()
                os.fsync(stream.fileno())
                info = os.fstat(stream.fileno())
                if info.st_nlink != 1 or not os.path.samestat(info, temp.lstat()):
                    raise ValueError()
                temp.replace(self.directory / "request")
        finally:
            temp.unlink(missing_ok=True)
        self.active = challenge, time.monotonic() + 180, binding
        number = hashlib.sha256(challenge.encode()).hexdigest()[:12].upper()
        instructions = (
            "业务人员和平台管理员各自使用预绑定的独立设备核对地址与号码，再由本机操作员提交签名。"
            "演示本人使用 Confirm.command。"
            if self.business else
            "本人在 mn01 上打开 Orchestrail196 目录中的 Confirm.command，核对地址与号码，再完成系统身份验证。"
        )
        response = HTMLResponse(f"""<!doctype html><html lang="zh"><meta charset="utf-8">
        <meta name="referrer" content="same-origin"><title>Orchestrail · 本人确认</title>
        <h1>在 mn01 上确认本次登录</h1>
        <p>核对码 <strong>{number}</strong> · 3 分钟内有效</p>
        <p>{instructions}</p>
        <p>仅限已登记设备对应的项目身份。此次确认不批准交付。若非本人发起，请关闭本页。</p>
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
