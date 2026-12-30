"""V2 后端内置受控 Git 推送与内部 GitLab REST API 交付服务（无外部 MCP 进程）。

安全不变量：
1. 仅允许非强推（禁止 --force / --force-with-lease 覆盖他人提交）；
2. 凭据通过独立凭据提供器在内存与临时 0700 GIT_ASKPASS 中注入，用完即销毁，绝不写入 .git/config 或暴露给 Agent；
3. 推送前校验本地 HEAD == tested_commit_sha，确保推送内容与已获批受测提交完全一致；
4. 不提供 MR Merge 或生产部署方法（遵循 V2-019）。
"""

from __future__ import annotations

import os
import re
import ssl
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

import httpx

from orchestrail_v2.delivery.port import RepoDeliveryRequest, RepoDeliveryResult
from orchestrail_v2.domain.models import DeliveryMode, RepoDeliveryStatus

from ..diagnostics import PrivateDict, private_requests, run_child

CredentialProvider = Callable[[str], tuple[str, str]]  # repo_key -> (username, token)


class DeliverySafetyError(RuntimeError):
    """违反内置受控 Git 交付安全约束时抛出。"""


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
    ) -> None:
        self._gitlab_base_url = gitlab_base_url.rstrip("/")
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", self._gitlab_base_url):
            raise DeliverySafetyError("HTTPS origin required")
        self.projects = projects or {}
        self.ca = ca_bundle
        self.timeout = min(30, max(1, timeout_seconds))
        self._credential_provider = credential_provider
        self._http = http_client or httpx.Client(
            timeout=self.timeout,
            trust_env=False,
            verify=ssl.create_default_context(cafile=ca_bundle),
        )

    def _verify_exact_local_head(self, worktree_path: str, expected_sha: str) -> str:
        proc = run_child(
            ["git", "-C", worktree_path, "rev-parse", "HEAD"],
            env={
                "PATH": os.environ["PATH"],
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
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
            raise DeliverySafetyError(
                "工作区 HEAD 与已获批受测提交不一致，已阻止推送"
            )
        return actual_sha

    def fetch_main(self, path, key, *, target="main"):
        if target != "main":
            from orchestrail_v2.api.drill190 import TARGETS

            if target not in TARGETS:
                raise DeliverySafetyError("invalid isolated target")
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
        if source_branch.startswith("+") or ":" in source_branch:
            raise DeliverySafetyError("非法分支名：禁止强制 refspec 覆盖")

        if self.projects:
            if remote_url != self._gitlab_base_url + "/" + self.projects[
                repo_key
            ] + ".git" or not remote_url.startswith("https://"):
                raise DeliverySafetyError("untrusted destination")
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
                    "GIT_CONFIG_GLOBAL": "/dev/null",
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
            }:
                raise DeliverySafetyError("unexpected git config")
        elif (
            not Path(remote_url).is_absolute()
            or Path(remote_url).resolve() != Path(remote_url)
            or not (Path(remote_url) / "HEAD").is_file()
        ):
            raise DeliverySafetyError("仅允许本地裸仓")
        username, token = self._credential_provider(repo_key)
        askpass_fd, askpass_path = tempfile.mkstemp(prefix="orchestrail-askpass-", suffix=".sh")
        try:
            os.fchmod(askpass_fd, stat.S_IRWXU)
            with os.fdopen(askpass_fd, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\n")
                fh.write('case "$1" in\n')
                fh.write('  *Username*) printf "%s\\n" "$ORCHESTRAIL_GIT_USER" ;;\n')
                fh.write('  *) printf "%s\\n" "$ORCHESTRAIL_GIT_TOKEN" ;;\n')
                fh.write("esac\n")

            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_ALLOW_PROTOCOL": "https" if self.projects else "file",
                "LC_ALL": "C",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_ASKPASS": askpass_path,
                "ORCHESTRAIL_GIT_USER": username,
                "ORCHESTRAIL_GIT_TOKEN": token,
            }
            if self.ca:
                env["GIT_SSL_CAINFO"] = self.ca
            # 显式使用精确 SHA:refs/heads/<branch> 非强推，避免依赖本地分支名漂移或隐式配置
            refspec = f"{commit_sha}:refs/heads/{source_branch}"
            proc = run_child(
                [
                    "git",
                    "-C",
                    worktree_path,
                    "-c",
                    "core.hooksPath=/dev/null",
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
                    *(
                        [
                            "fetch",
                            "--no-tags",
                            remote_url,
                            f"refs/heads/{source_branch}:refs/heads/{source_branch}",
                        ]
                        if fetch
                        else ["push", "--porcelain", remote_url, refspec]
                    ),
                ],
                env=env,
                timeout=self.timeout,
                capture_output=True,
                text=False,
                check=False,
            )
            if proc.returncode != 0:
                raise DeliverySafetyError("受控 Git 推送失败")
        finally:
            Path(askpass_path).unlink(missing_ok=True)

    def push_branch(self, req: RepoDeliveryRequest) -> RepoDeliveryResult:
        if req.mode != DeliveryMode.REAL:
            raise DeliverySafetyError("BuiltinGitLabDeliveryService 仅接受 REAL 模式请求")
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

    def _read(self, url, **kwargs):
        for attempt in range(2):
            try:
                with private_requests():
                    response = self._http.get(url, **kwargs)
                if response.headers.get("x-next-page") or 'rel="next"' in response.headers.get(
                    "link", ""
                ):
                    raise ValueError("ambiguous page")
                if response.status_code not in (502, 503, 504) or attempt:
                    return response
            except httpx.TransportError:
                if attempt:
                    raise httpx.ReadTimeout("GitLab unavailable") from None

    def _gitlab_headers(self, repo_key: str) -> dict[str, str]:
        _, token = self._credential_provider(repo_key)
        return PrivateDict({"PRIVATE-TOKEN": token, "Content-Type": "application/json"})

    def _mr_url(self, req, mr):
        iid = mr["iid"]
        if type(iid) is not int or iid < 1:
            raise DeliverySafetyError("invalid MR")
        return f"{self._gitlab_base_url}/{req.gitlab_project_path}/-/merge_requests/{iid}"

    def _list_open_mrs(self, req: RepoDeliveryRequest) -> list[dict]:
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
        resp.raise_for_status()
        return self._checked_mrs(list(resp.json()), req.source_branch)

    def member_can_push(self, project, user, *, repo_key):
        url = f"{self._gitlab_base_url}/api/v4/projects/{quote(self.projects.get(repo_key, project), safe='')}/members/all/{quote(user, safe='')}"
        resp = self._read(url, headers=self._gitlab_headers(repo_key))
        resp.raise_for_status()
        return resp.json().get("can_push") is True

    def commit_history(self, project, start, end, *, repo_key):
        url = f"{self._gitlab_base_url}/api/v4/projects/{quote(self.projects.get(repo_key, project), safe='')}/repository/compare"
        resp = self._read(
            url,
            headers=self._gitlab_headers(repo_key),
            params={"from": start, "to": end},
        )
        resp.raise_for_status()
        return resp.json()["commits"]

    def fetch_branch_head(self, project, branch, *, repo_key):
        url = f"{self._gitlab_base_url}/api/v4/projects/{quote(self.projects.get(repo_key, project), safe='')}/repository/branches/{quote(branch, safe='')}"
        response = self._read(url, headers=self._gitlab_headers(repo_key))
        if response.status_code == 404:
            return None
        response.raise_for_status()
        sha = response.json()["commit"]["id"]
        if self.projects and not re.fullmatch("[a-f0-9]{40}", sha):
            raise ValueError("invalid head")
        return sha

    def inspect_previous_mr(self, project, branch, *, repo_key):
        url = f"{self._gitlab_base_url}/api/v4/projects/{quote(self.projects.get(repo_key, project), safe='')}/merge_requests"
        response = self._read(
            url,
            headers=self._gitlab_headers(repo_key),
            params={"source_branch": branch},
        )
        response.raise_for_status()
        return self._checked_mrs(response.json(), branch)

    def _checked_mrs(self, items, branch):
        if self.projects:
            for item in items:
                if (
                    type(item["iid"]) is not int
                    or item["iid"] < 1
                    or item["source_branch"] != branch
                    or item["source_project_id"] != item["target_project_id"]
                ):
                    raise ValueError("untrusted MR")
        return items

    @private_requests()
    def upsert_mr(self, req: RepoDeliveryRequest, *, previous=None) -> RepoDeliveryResult:
        if req.mode != DeliveryMode.REAL:
            raise DeliverySafetyError("BuiltinGitLabDeliveryService 仅接受 REAL 模式请求")
        existing = self._list_open_mrs(req)
        if previous:
            if (
                len(existing) != 1
                or f"!{existing[0]['iid']}" != previous
                or existing[0]["sha"] != req.tested_commit_sha
            ):
                raise DeliverySafetyError("原 MR 已变化")
            url = f"{self._gitlab_base_url}/api/v4/projects/{quote(req.gitlab_project_path, safe='')}/merge_requests/{existing[0]['iid']}"
            response = self._http.put(
                url,
                headers=self._gitlab_headers(req.repo_key),
                json=dict(title=req.mr_title, description=req.mr_description),
            )
            response.raise_for_status()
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
        resp = self._http.post(
            url,
            headers=self._gitlab_headers(req.repo_key),
            json={
                "source_branch": req.source_branch,
                "target_branch": req.target_branch,
                "title": req.mr_title,
                "description": req.mr_description,
            },
        )
        resp.raise_for_status()
        mr = resp.json()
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
        resp.raise_for_status()
        mr = resp.json()
        return {
            "mr_ref": f"!{mr['iid']}",
            "merge_state": str(mr.get("state", "unknown")).upper(),
            "sha": str(mr.get("sha", "")),
        }
