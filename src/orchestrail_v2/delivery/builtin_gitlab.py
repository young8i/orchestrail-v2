"""V2 后端内置受控 Git 推送与内部 GitLab REST API 交付服务（无外部 MCP 进程）。

安全不变量：
1. 仅允许非强推（禁止 --force / --force-with-lease 覆盖他人提交）；
2. 凭据通过独立凭据提供器在内存与临时 0700 GIT_ASKPASS 中注入，用完即销毁，绝不写入 .git/config 或暴露给 Agent；
3. 推送前校验本地 HEAD == tested_commit_sha，确保推送内容与已获批受测提交完全一致；
4. 不提供 MR Merge 或生产部署方法（遵循 V2-019）。
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import time
from contextvars import ContextVar
import os
import re
import ssl
import tempfile
from collections.abc import Callable
from pathlib import Path
from types import MappingProxyType
from urllib.parse import quote, urlsplit

import httpx
from fastapi import HTTPException

from orchestrail_v2.delivery.port import RepoDeliveryRequest, RepoDeliveryResult
from orchestrail_v2.domain.models import DeliveryMode, RepoDeliveryStatus

from ..ai.drivers.live import unique
from ..api.errors import MESSAGES, fail
from ..diagnostics import PrivateDict, private_requests, run_child
from ..workspace import registry
from ..workspace.git import askpass

CredentialProvider = Callable[[str], tuple[str, str]]  # repo_key -> (username, token)


class DeliverySafetyError(RuntimeError):
    """违反内置受控 Git 交付安全约束时抛出。"""


class TransportViolation(HTTPException, DeliverySafetyError):
    def __init__(self, reason):
        code = "GITLAB_HTTP_POLICY_VIOLATION"
        super().__init__(
            422,
            dict(
                code=code,
                message=MESSAGES[code],
                retryable=False,
                details=dict(policy_reason=reason, counts_against_fix_limit=False),
            ),
        )


def check_origin(origin, policy, pin):
    if (
        not isinstance(origin, str)
        or not registry.origin_allowed(origin, pin)
        or (policy, pin)
        != ((registry.HTTP, origin) if origin.startswith("http://") else (registry.HTTPS, None))
    ):
        raise TransportViolation("ORIGIN")


def reject_proxy():
    if any(k.casefold().endswith("_proxy") and v for k, v in os.environ.items()):
        raise TransportViolation("PROXY")


def checked_json(response):
    if not response.is_success:
        raise httpx.HTTPError("GitLab request denied")
    try:
        return json.loads(response.content, object_pairs_hook=unique)
    except (TypeError, ValueError, RecursionError):
        pass
    raise ValueError("invalid GitLab response")


MAX_RESPONSE = 1024 * 1024
deadline = ContextVar("probe_deadline", default=None)


def remaining(timeout):
    end = deadline.get()
    if end is not None:
        timeout = min(timeout, end - time.monotonic())
        if timeout <= 0:
            raise httpx.ReadTimeout("probe expired")
    return timeout


def validate_web_origin(origin, policy, confirm=False, pem=None):
    reject_proxy()
    if not registry.web_origin(origin, policy, confirm, pem):
        raise TransportViolation("ORIGIN")
    if pem is not None:
        try:
            if ("PRIVATE KEY" in pem or len(pem.encode()) > 32768
                    or not re.fullmatch(r"(?:\s*-----BEGIN CERTIFICATE-----[a-zA-Z0-9+/=\s]+"
                                        r"-----END CERTIFICATE-----\s*)+", pem)):
                raise ValueError()
            ssl.create_default_context(cadata=pem)
        except (ValueError, ssl.SSLError):
            raise TransportViolation("CA_BUNDLE") from None


def pin_address(origin):
    try:
        return registry.resolve_host(origin)[0]
    except ValueError:
        raise TransportViolation("DNS") from None


class PinnedTransport(httpx.HTTPTransport):
    """A pool serves one authority. Dial only the approved numeric address."""

    def __init__(self, origin, context):
        super().__init__(verify=context, trust_env=False)
        self.origin = origin

    def handle_request(self, request):
        ip = pin_address(self.origin)
        remaining(30)
        # Preserve Host, certificate hostname validation and SNI. The pool only
        # sees an IP literal, so there is no second DNS lookup at connect time.
        bound = httpx.Request(
            request.method, request.url.copy_with(host=ip), headers=request.headers,
            stream=request.stream, extensions=dict(request.extensions, sni_hostname=request.url.host),
        )
        return super().handle_request(bound)


def no_cookies(request):
    request.headers.pop("cookie", None)


def bounded_response(response, *, digest=False):
    if response.is_redirect:
        raise TransportViolation("REDIRECT")
    if response.headers.get("content-encoding", "identity").casefold() != "identity":
        raise ValueError("unsupported upstream encoding")
    if int(response.headers.get("content-length", 0)) > MAX_RESPONSE:
        raise ValueError("oversized upstream")
    body = bytearray()
    sha = hashlib.sha256() if digest and response.status_code == 200 else None
    size = 0
    for chunk in response.iter_bytes():
        remaining(30)
        size += len(chunk)
        if size > MAX_RESPONSE:
            raise ValueError("oversized upstream")
        if sha:
            sha.update(chunk)
        elif not digest:
            body.extend(chunk)
    result = httpx.Response(response.status_code, headers=response.headers,
                            request=response.request, content=bytes(body))
    if sha:
        result.extensions.update(sha256=sha.hexdigest(), size_bytes=size)
    return result


class BuiltinGitLabDeliveryService:
    """内置受控 Git CLI 推送 + 内部 GitLab REST API（创建/更新/只读对账 MR）。"""

    def __init__(
        self,
        *,
        gitlab_base_url: str,
        credential_provider: CredentialProvider,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 30.0,
        projects=None,
        ca_bundle=None,
        transport_policy=registry.HTTPS,
        controlled_http_origin=None,
        targets=None,
        project_ids=None,
        managed=False,
        ca_pem=None,
    ) -> None:
        check_origin(gitlab_base_url, transport_policy, controlled_http_origin)
        self._origin = self._gitlab_base_url = gitlab_base_url
        self._policy = transport_policy
        self.projects = MappingProxyType(dict(projects or {}))
        self.targets = MappingProxyType(dict(targets or {}))
        self.project_ids = MappingProxyType(dict(project_ids or {}))
        if (
            self.projects
            and http_client
            and (http_client.trust_env or http_client.follow_redirects)
        ):
            raise TransportViolation("CLIENT_POLICY")
        if (transport_policy == registry.HTTP and not self.projects) or any(
            not re.fullmatch(r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)+[A-Za-z0-9_][A-Za-z0-9_.-]*", path)
            or path.endswith(".git")
            for path in self.projects.values()
        ):
            raise TransportViolation("PROJECT_PATH")
        self.managed = managed
        self.ca = ca_bundle
        self.timeout = min(30, max(1, timeout_seconds))
        self._credential_provider = credential_provider
        if http_client is None:
            context = ssl.create_default_context(cafile=ca_bundle, cadata=ca_pem)
            # A legacy, explicitly installed numeric address is already pinned.
            # Web-managed endpoints additionally vet numeric addresses on every use.
            pin = managed
            if self.targets:
                try:
                    ipaddress.ip_address(urlsplit(self._origin).hostname)
                except ValueError:
                    pin = True
            http_client = httpx.Client(
                timeout=self.timeout, trust_env=False, follow_redirects=False, verify=context,
                event_hooks={"request": [no_cookies]},
                transport=PinnedTransport(self._origin, context)
                if pin and transport_policy == registry.HTTPS else None,
            )
        self._http = http_client

    def _bound(self):
        if self._gitlab_base_url != self._origin:
            raise TransportViolation("ORIGIN")
        if self.managed:
            validate_web_origin(self._origin, self._policy, True)
            if self._http.trust_env or self._http.follow_redirects:
                raise TransportViolation("CLIENT_POLICY")
        if self._policy == registry.HTTP or self.targets:
            reject_proxy()

    def _destination(self, req):
        self._bound()
        if self.projects and (
            self.projects.get(req.repo_key) != req.gitlab_project_path
            or (req.remote_url if getattr(req, "remote_url", "") else None)
            not in (None, self._origin + "/" + req.gitlab_project_path + ".git")
            or self.targets
            and (
                not req.remote_url
                or self.targets.get(req.repo_key) != req.target_branch
                or req.source_branch == req.target_branch
            )
        ):
            raise TransportViolation("PROJECT_PATH")

    def _verify_exact_local_head(self, worktree_path: str, expected_sha: str) -> str:
        proc = run_child(
            ["git", "-C", worktree_path, "rev-parse", "HEAD"],
            env={
                "PATH": os.environ["PATH"],
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_ALLOW_PROTOCOL": "",
            },
            capture_output=True,
            timeout=self.timeout,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise DeliverySafetyError("无法读取工作区 HEAD")
        actual_sha = proc.stdout.strip()
        if actual_sha != expected_sha:
            raise DeliverySafetyError("工作区 HEAD 与已获批受测提交不一致，已阻止推送")
        return actual_sha

    def fetch_main(self, path, key, *, target="main"):
        if target != "main":
            from orchestrail_v2.api.drill190 import TARGETS

            if target not in TARGETS:
                raise DeliverySafetyError("invalid isolated target")
        self.fetch_branch(path, key, target=target)

    def fetch_branch(self, path, key, *, target):
        self._bound()
        registry.branch(target)
        if key not in self.projects or (self.targets and self.targets.get(key) != target):
            fail(422, "REPO_TARGET_BRANCH_INVALID", reason="UNREGISTERED_REF")
        self._run_controlled_git_push(
            worktree_path=str(path),
            remote_url=self._gitlab_base_url + "/" + self.projects[key] + ".git",
            commit_sha="",
            source_branch=target,
            repo_key=key,
            fetch=True,
        )

    def _run_controlled_git_push(
        self,
        *,
        worktree_path: str,
        remote_url: str,
        commit_sha: str,
        source_branch: str,
        repo_key: str,
        fetch=False,
    ) -> None:
        self._bound()
        if (not fetch and source_branch.startswith("+")) or ":" in source_branch:
            raise DeliverySafetyError("非法分支名：禁止强制 refspec 覆盖")

        registry.branch(source_branch)
        if self.projects:
            if (
                repo_key not in self.projects
                or remote_url != self._origin + "/" + self.projects[repo_key] + ".git"
            ):
                raise TransportViolation("PROJECT_PATH")
            config = run_child(
                [
                    "git",
                    "-C",
                    worktree_path,
                    "config",
                    "--local",
                    "--no-includes",
                    "--name-only",
                    "--list",
                ],
                capture_output=True,
                timeout=5,
                check=True,
                text=True,
                env={
                    "PATH": os.environ["PATH"],
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull,
                },
            )
            if set(config.stdout.splitlines()) - {
                "core.repositoryformatversion",
                "core.filemode",
                "core.bare",
                "core.logallrefupdates",
                "core.ignorecase",
                "core.precomposeunicode",
                "core.symlinks",
                "orchestrail.source",
            }:
                raise DeliverySafetyError("unexpected git config")
        elif (
            not Path(remote_url).is_absolute()
            or Path(remote_url).resolve() != Path(remote_url)
            or not (Path(remote_url) / "HEAD").is_file()
        ):
            raise DeliverySafetyError("仅允许本地裸仓")
        with (
            tempfile.TemporaryDirectory(prefix="orchestrail-git-") as home,
            askpass(home, self._credentials(repo_key)) as env,
        ):
            env.update(
                GIT_ALLOW_PROTOCOL=self._origin.split(":")[0] if self.projects else "file",
                HOME=home,
                ORCHESTRAIL_GIT_TOKEN=env["OT_PASS"],
            )
            if self.ca:
                env["GIT_SSL_CAINFO"] = self.ca
            pins = []
            if self.managed and self._policy == registry.HTTPS:
                url = urlsplit(self._origin)
                ip = pin_address(self._origin)
                target = f"[{ip}]" if ":" in ip else ip
                pins = ["-c", f"http.curloptResolve={url.hostname}:{url.port or 443}:{target}"]
            # 显式使用精确 SHA:refs/heads/<branch> 非强推，避免依赖本地分支名漂移或隐式配置
            refspec = f"{commit_sha}:refs/heads/{source_branch}"
            proc = run_child(
                [
                    "git",
                    "-C",
                    worktree_path,
                    "-c",
                    "core.hooksPath=" + os.devnull,
                    "-c",
                    "core.fsmonitor=false",
                    "-c",
                    "http.proxy=",
                    "-c",
                    "push.followTags=false",
                    "-c",
                    "push.recurseSubmodules=no",
                    "-c",
                    "credential.helper=",
                    "-c",
                    "http.followRedirects=false",
                    "-c",
                    "http.sslVerify=true",
                    *pins,
                    *(
                        [
                            "fetch",
                            "--no-tags",
                            "--no-recurse-submodules",
                            "--no-write-fetch-head",
                            remote_url,
                            f"refs/heads/{source_branch}:refs/heads/{source_branch}",
                        ]
                        if fetch
                        else ["push", "--porcelain", remote_url, refspec]
                    ),
                ],
                env=env,
                shell=False,
                timeout=self.timeout,
                capture_output=True,
                text=False,
                check=False,
            )
            if proc.returncode != 0:
                if re.search(rb"\b30[12378]\b|redirect", proc.stderr, re.IGNORECASE):
                    raise TransportViolation("REDIRECT")
                if fetch and b"couldn't find remote ref" in proc.stderr:
                    fail(422, "REPO_TARGET_BRANCH_INVALID", reason="MISSING_REF")
                raise DeliverySafetyError("受控 Git 操作失败")

    def _credentials(self, repo_key):
        try:
            username, token = self._credential_provider(repo_key)
            if all(
                isinstance(v, str) and v.isascii() and v.isprintable() and v and " " not in v
                for v in (username, token)
            ):
                return PrivateDict(username=username, password=token)
        except Exception:
            pass
        raise DeliverySafetyError("missing GitLab credentials")

    def push_branch(self, req: RepoDeliveryRequest) -> RepoDeliveryResult:
        if req.mode != DeliveryMode.REAL:
            raise DeliverySafetyError("BuiltinGitLabDeliveryService 仅接受 REAL 模式请求")
        self._destination(req)
        self._verify_exact_local_head(req.worktree_path, req.tested_commit_sha)
        self._run_controlled_git_push(
            worktree_path=req.worktree_path,
            remote_url=req.remote_url,
            commit_sha=req.tested_commit_sha,
            source_branch=req.source_branch,
            repo_key=req.repo_key,
        )
        return RepoDeliveryResult(
            repo_key=req.repo_key,
            mode=DeliveryMode.REAL,
            status=RepoDeliveryStatus.PUSHED,
            effect_key=req.effect_keys.push_key,
            tested_commit_sha=req.tested_commit_sha,
            remote_head_sha=req.tested_commit_sha,
            detail="受控非强推已完成，凭据未写入工作区配置。",
            real_remote_writes=1,
        )

    @private_requests()
    def _send(self, method, url, *, digest=False, **kwargs):
        self._bound()
        if not url.startswith(self._origin + "/api/v4/"):
            raise TransportViolation("ORIGIN")
        try:
            request = httpx.Request(method, url, **kwargs)
            if method == "GET" and self.targets:
                headers = PrivateDict(kwargs.pop("headers", {}))
                headers["Accept-Encoding"] = "identity"
                with self._http.stream(method, url, auth=None, follow_redirects=False,
                                       headers=headers, timeout=remaining(self.timeout),
                                       **kwargs) as stream:
                    response = bounded_response(stream, digest=digest)
            else:
                response = self._http.send(request, follow_redirects=False, auth=None)
        except TransportViolation:
            raise
        except httpx.TransportError:
            error = httpx.ReadTimeout("GitLab unavailable")
        except Exception:
            error = httpx.HTTPError("GitLab unavailable")
        else:
            if response.is_redirect or response.url != request.url:
                raise TransportViolation("REDIRECT")
            if response.headers.get("x-next-page") or "next" in response.links:
                raise ValueError("ambiguous page")
            return response
        raise error

    def _read(self, url, **kwargs):
        for attempt in range(2):
            try:
                response = self._send("GET", url, **kwargs)
                if response.status_code not in (502, 503, 504) or attempt:
                    return response
            except httpx.TransportError:
                if attempt:
                    raise

    def _gitlab_headers(self, repo_key: str) -> dict[str, str]:
        if self.projects and repo_key not in self.projects:
            raise TransportViolation("PROJECT_PATH")
        token = self._credentials(repo_key)["password"]
        return PrivateDict({"PRIVATE-TOKEN": token, "Content-Type": "application/json"})

    def _mr_url(self, req, mr):
        iid = mr["iid"]
        if type(iid) is not int or iid < 1:
            raise DeliverySafetyError("invalid MR")
        return f"{self._gitlab_base_url}/{req.gitlab_project_path}/-/merge_requests/{iid}"

    def _list_open_mrs(self, req: RepoDeliveryRequest) -> list[dict]:
        self._destination(req)
        encoded_proj = quote(req.gitlab_project_path, safe="")
        url = f"{self._gitlab_base_url}/api/v4/projects/{encoded_proj}/merge_requests"
        resp = self._read(
            url,
            headers=self._gitlab_headers(req.repo_key),
            params={
                "source_branch": req.source_branch,
                "target_branch": req.target_branch,
                "state": "opened",
            },
        )
        return self._checked_mrs(
            checked_json(resp), req.source_branch, req.repo_key, req.target_branch
        )

    def member_can_push(self, project, user, *, repo_key):
        url = f"{self._gitlab_base_url}/api/v4/projects/{quote(self.projects.get(repo_key, project), safe='')}/members/all/{quote(user, safe='')}"
        resp = self._read(url, headers=self._gitlab_headers(repo_key))
        return checked_json(resp).get("can_push") is True

    def commit_history(self, project, start, end, *, repo_key):
        url = f"{self._gitlab_base_url}/api/v4/projects/{quote(self.projects.get(repo_key, project), safe='')}/repository/compare"
        resp = self._read(
            url,
            headers=self._gitlab_headers(repo_key),
            params={"from": start, "to": end},
        )
        return checked_json(resp)["commits"]

    def fetch_branch_head(self, project, branch, *, repo_key):
        url = f"{self._gitlab_base_url}/api/v4/projects/{quote(self.projects.get(repo_key, project), safe='')}/repository/branches/{quote(branch, safe='')}"
        response = self._read(url, headers=self._gitlab_headers(repo_key))
        if response.status_code == 404:
            return None
        sha = checked_json(response)["commit"]["id"]
        if self.projects and not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", sha):
            raise ValueError("invalid head")
        return sha

    def inspect_previous_mr(self, project, branch, *, repo_key):
        url = f"{self._gitlab_base_url}/api/v4/projects/{quote(self.projects.get(repo_key, project), safe='')}/merge_requests"
        response = self._read(
            url,
            headers=self._gitlab_headers(repo_key),
            params={"source_branch": branch},
        )
        return self._checked_mrs(checked_json(response), branch, repo_key)

    def _checked_mrs(self, items, branch, key, target=None):
        if self.projects:
            for item in items:
                if (
                    type(item["iid"]) is not int
                    or item["iid"] < 1
                    or item["source_branch"] != branch
                    or item["source_project_id"] != item["target_project_id"]
                    or (target and item.get("target_branch") != target)
                    or (
                        self.project_ids
                        and (
                            type(item["source_project_id"]) is not int
                            or type(item["target_project_id"]) is not int
                            or item["target_project_id"] != self.project_ids[key]
                            or item.get("state") not in ("opened", "closed", "merged")
                            or not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", item.get("sha", ""))
                        )
                    )
                ):
                    raise ValueError("untrusted MR")
        return items

    @private_requests()
    def upsert_mr(self, req: RepoDeliveryRequest, *, previous=None) -> RepoDeliveryResult:
        if req.mode != DeliveryMode.REAL:
            raise DeliverySafetyError("BuiltinGitLabDeliveryService 仅接受 REAL 模式请求")
        self._destination(req)
        existing = self._list_open_mrs(req)
        if previous:
            if (
                len(existing) != 1
                or f"!{existing[0]['iid']}" != previous
                or existing[0]["sha"] != req.tested_commit_sha
            ):
                raise DeliverySafetyError("原 MR 已变化")
            url = f"{self._gitlab_base_url}/api/v4/projects/{quote(req.gitlab_project_path, safe='')}/merge_requests/{existing[0]['iid']}"
            response = self._send(
                "PUT",
                url,
                headers=self._gitlab_headers(req.repo_key),
                json=dict(title=req.mr_title, description=req.mr_description),
            )
            if not response.is_success:
                raise httpx.HTTPError("GitLab request denied")
            from dataclasses import replace

            return replace(self.reconcile_repo(req), real_remote_writes=1)
        if len(existing) == 1:
            mr = existing[0]
            if mr.get("sha") == req.tested_commit_sha:
                return RepoDeliveryResult(
                    repo_key=req.repo_key,
                    mode=DeliveryMode.REAL,
                    status=RepoDeliveryStatus.MR_VERIFIED,
                    effect_key=req.effect_keys.mr_key,
                    tested_commit_sha=req.tested_commit_sha,
                    remote_head_sha=mr.get("sha"),
                    mr_ref=f"!{mr['iid']}",
                    mr_url=self._mr_url(req, mr),
                    merge_state=str(mr.get("state", "opened")).upper(),
                    detail="幂等复用已有开放 MR，远端提交与受测提交一致。",
                    real_remote_writes=0,
                )
            return RepoDeliveryResult(
                repo_key=req.repo_key,
                mode=DeliveryMode.REAL,
                status=RepoDeliveryStatus.UNKNOWN,
                effect_key=req.effect_keys.mr_key,
                tested_commit_sha=req.tested_commit_sha,
                remote_head_sha=mr.get("sha"),
                mr_ref=f"!{mr['iid']}",
                detail="远端开放 MR 提交与本轮受测提交不匹配，已暂停避免覆盖。",
                real_remote_writes=0,
            )
        if len(existing) > 1:
            return RepoDeliveryResult(
                repo_key=req.repo_key,
                mode=DeliveryMode.REAL,
                status=RepoDeliveryStatus.UNKNOWN,
                effect_key=req.effect_keys.mr_key,
                tested_commit_sha=req.tested_commit_sha,
                detail="检测到多个候选开放 MR，保持阻塞待人工核对。",
                real_remote_writes=0,
            )

        encoded_proj = quote(req.gitlab_project_path, safe="")
        url = f"{self._gitlab_base_url}/api/v4/projects/{encoded_proj}/merge_requests"
        resp = self._send(
            "POST",
            url,
            headers=self._gitlab_headers(req.repo_key),
            json={
                "source_branch": req.source_branch,
                "target_branch": req.target_branch,
                "title": req.mr_title,
                "description": req.mr_description,
            },
        )
        mr = checked_json(resp)
        if self.project_ids:
            self._checked_mrs([mr], req.source_branch, req.repo_key, req.target_branch)
            if mr["sha"] != req.tested_commit_sha or mr["state"] != "opened":
                raise DeliverySafetyError("unverified MR")
        return RepoDeliveryResult(
            repo_key=req.repo_key,
            mode=DeliveryMode.REAL,
            status=RepoDeliveryStatus.MR_VERIFIED,
            effect_key=req.effect_keys.mr_key,
            tested_commit_sha=req.tested_commit_sha,
            remote_head_sha=mr.get("sha", req.tested_commit_sha),
            mr_ref=f"!{mr['iid']}",
            mr_url=self._mr_url(req, mr),
            merge_state=str(mr.get("state", "opened")).upper(),
            detail="已通过内置 GitLab REST API 创建并核实 MR（不自动合并）。",
            real_remote_writes=1,
        )

    def reconcile_repo(self, req: RepoDeliveryRequest) -> RepoDeliveryResult:
        """写入超时或响应丢失时执行只读远端对账，绝不主动重推或新建 MR。"""
        existing = self._list_open_mrs(req)
        matched = [m for m in existing if m.get("sha") == req.tested_commit_sha]
        if len(existing) == len(matched) == 1:
            mr = matched[0]
            return RepoDeliveryResult(
                repo_key=req.repo_key,
                mode=DeliveryMode.REAL,
                status=RepoDeliveryStatus.MR_VERIFIED,
                effect_key=req.effect_keys.mr_key,
                tested_commit_sha=req.tested_commit_sha,
                remote_head_sha=mr.get("sha"),
                mr_ref=f"!{mr['iid']}",
                mr_url=self._mr_url(req, mr),
                merge_state=str(mr.get("state", "opened")).upper(),
                detail="只读对账唯一匹配远端 MR，直接补记结果且零重复写入。",
                real_remote_writes=0,
            )
        return RepoDeliveryResult(
            repo_key=req.repo_key,
            mode=DeliveryMode.REAL,
            status=RepoDeliveryStatus.UNKNOWN,
            effect_key=req.effect_keys.mr_key,
            tested_commit_sha=req.tested_commit_sha,
            detail="远端未找到唯一精确匹配 MR，保持待核对状态（严禁自动重发）。",
            real_remote_writes=0,
        )

    def fetch_mr_observation(
        self, gitlab_project_path: str, mr_iid: int, *, repo_key: str = "default"
    ) -> dict[str, str]:
        encoded_proj = quote(self.projects.get(repo_key, gitlab_project_path), safe="")
        url = f"{self._gitlab_base_url}/api/v4/projects/{encoded_proj}/merge_requests/{mr_iid}"
        resp = self._read(url, headers=self._gitlab_headers(repo_key))
        mr = checked_json(resp)
        if self.project_ids:
            self._checked_mrs([mr], mr["source_branch"], repo_key, self.targets[repo_key])
            if mr["iid"] != mr_iid:
                raise ValueError("untrusted MR")
        return {
            "mr_ref": f"!{mr['iid']}",
            "merge_state": str(mr.get("state", "unknown")).upper(),
            "sha": str(mr.get("sha", "")),
        }
