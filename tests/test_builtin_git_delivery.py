"""V2-006 内置受控 Git 推送与内部 GitLab REST API 交付服务自动化测试（无外部 MCP）。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import httpx
import pytest

from orchestrail_v2.delivery.builtin_gitlab import BuiltinGitLabDeliveryService, DeliverySafetyError
from orchestrail_v2.delivery.dry_run import DryRunDeliveryAdapter
from orchestrail_v2.delivery.port import RepoDeliveryRequest
from orchestrail_v2.domain.models import DeliveryMode, RepoDeliveryStatus


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def _init_local_worktree_and_bare_remote(tmp_path: Path) -> tuple[Path, Path, str]:
    remote_bare = tmp_path / "remote-shop-web.git"
    worktree = tmp_path / "wt-shop-web"
    remote_bare.mkdir()
    worktree.mkdir()

    _git(remote_bare, "init", "--bare")
    _git(worktree, "init", "-b", "main")
    _git(worktree, "config", "user.name", "Orchestrail Bot")
    _git(worktree, "config", "user.email", "bot@orchestrail.local")
    (worktree / "order_search.ts").write_text("export const exactMatch = true;\n", encoding="utf-8")
    _git(worktree, "add", "order_search.ts")
    _git(worktree, "commit", "-m", "TASK-1024: 订单号精确查询")
    head_sha = _git(worktree, "rev-parse", "HEAD")
    return worktree, remote_bare, head_sha


def test_dry_run_adapter_guarantees_zero_real_writes() -> None:
    adapter = DryRunDeliveryAdapter()
    req = RepoDeliveryRequest(
        delivery_id="DEL-SIM-1",
        task_id="TASK-1024",
        revision_id="REV-1024-1",
        repo_key="shop-web",
        worktree_path="/nonexistent",
        remote_url="https://gitlab.internal/mall-core/shop-web.git",
        gitlab_project_path="mall-core/shop-web",
        source_branch="orchestrail/task-1024-v1",
        target_branch="main",
        tested_commit_sha="a31f02c",
        mr_title="TASK-1024 模拟交付",
        mr_description="simulation",
        mode=DeliveryMode.SIMULATION,
    )
    push_res = adapter.push_branch(req)
    mr_res = adapter.upsert_mr(req)
    assert push_res.status == RepoDeliveryStatus.SIMULATED
    assert push_res.real_remote_writes == 0
    assert mr_res.status == RepoDeliveryStatus.SIMULATED
    assert mr_res.mr_ref is None
    assert mr_res.real_remote_writes == 0


def test_builtin_controlled_git_push_to_real_bare_repo_without_leaking_credentials(tmp_path: Path) -> None:
    worktree, remote_bare, head_sha = _init_local_worktree_and_bare_remote(tmp_path)
    secret_token = "glpat-super-secret-never-persist"

    created_mrs: list[dict] = []

    def mock_gitlab_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("PRIVATE-TOKEN") == secret_token
        if request.method == "GET" and request.url.path.endswith("/merge_requests"):
            return httpx.Response(200, json=created_mrs)
        if request.method == "POST" and request.url.path.endswith("/merge_requests"):
            payload = json.loads(request.content.decode("utf-8"))
            mr = {
                "iid": 83,
                "sha": head_sha,
                "state": "opened",
                "title": payload["title"],
                "web_url": "https://gitlab.internal/mall-core/shop-web/-/merge_requests/83",
            }
            created_mrs.append(mr)
            return httpx.Response(201, json=mr)
        if request.method == "GET" and request.url.path.endswith("/merge_requests/83"):
            return httpx.Response(200, json=created_mrs[0])
        return httpx.Response(404)

    http_client = httpx.Client(transport=httpx.MockTransport(mock_gitlab_handler))
    svc = BuiltinGitLabDeliveryService(
        gitlab_base_url="https://gitlab.internal",
        credential_provider=lambda _repo: ("oauth2", secret_token),
        http_client=http_client,
    )

    req = RepoDeliveryRequest(
        delivery_id="DEL-1024-1",
        task_id="TASK-1024",
        revision_id="REV-1024-1",
        repo_key="shop-web",
        worktree_path=str(worktree),
        remote_url=str(remote_bare),
        gitlab_project_path="mall-core/shop-web",
        source_branch="orchestrail/task-1024-v1",
        target_branch="main",
        tested_commit_sha=head_sha,
        mr_title="TASK-1024: 订单列表按完整订单号精确查询",
        mr_description="绑定受测提交 " + head_sha,
        mode=DeliveryMode.REAL,
    )

    # 1. 执行内置受控非强推到真实 bare 仓库
    push_res = svc.push_branch(req)
    assert push_res.status == RepoDeliveryStatus.PUSHED
    assert push_res.remote_head_sha == head_sha
    assert _git(remote_bare, "rev-parse", "refs/heads/orchestrail/task-1024-v1") == head_sha

    # 2. 验证凭据绝对未写入 .git/config
    git_config_text = (worktree / ".git" / "config").read_text(encoding="utf-8")
    assert secret_token not in git_config_text

    # 3. 创建 MR，再重复调用验证幂等复用且零重复创建
    mr1 = svc.upsert_mr(req)
    assert mr1.status == RepoDeliveryStatus.MR_VERIFIED
    assert mr1.mr_ref == "!83"
    assert mr1.real_remote_writes == 1

    mr2 = svc.upsert_mr(req)
    assert mr2.status == RepoDeliveryStatus.MR_VERIFIED
    assert mr2.mr_ref == "!83"
    assert mr2.real_remote_writes == 0
    assert len(created_mrs) == 1

    # 4. 超时/未知对账只读查明唯一匹配，不重推、不重复建 MR
    reconciled = svc.reconcile_repo(req)
    assert reconciled.status == RepoDeliveryStatus.MR_VERIFIED
    assert reconciled.mr_ref == "!83"
    assert reconciled.real_remote_writes == 0

    # 5. 只读刷新合并状态，且确认服务不暴露任何 merge 方法（遵循 V2-019）
    obs = svc.fetch_mr_observation("mall-core/shop-web", 83, repo_key="shop-web")
    assert obs["merge_state"] == "OPENED"
    assert not hasattr(svc, "merge_mr")


def test_builtin_git_push_blocks_head_mismatch_and_force_refspec(tmp_path: Path) -> None:
    worktree, remote_bare, head_sha = _init_local_worktree_and_bare_remote(tmp_path)
    svc = BuiltinGitLabDeliveryService(
        gitlab_base_url="https://gitlab.internal",
        credential_provider=lambda _repo: ("oauth2", "token"),
    )

    # 提交不一致必须拦截
    bad_sha_req = RepoDeliveryRequest(
        delivery_id="DEL-1",
        task_id="TASK-1024",
        revision_id="REV-1024-1",
        repo_key="shop-web",
        worktree_path=str(worktree),
        remote_url=str(remote_bare),
        gitlab_project_path="mall-core/shop-web",
        source_branch="orchestrail/task-1024-v1",
        target_branch="main",
        tested_commit_sha="0000000000000000000000000000000000000000",
        mr_title="t",
        mr_description="d",
    )
    with pytest.raises(DeliverySafetyError, match="不一致"):
        svc.push_branch(bad_sha_req)

    # 非法强推分支名必须拦截
    force_req = RepoDeliveryRequest(
        delivery_id="DEL-1",
        task_id="TASK-1024",
        revision_id="REV-1024-1",
        repo_key="shop-web",
        worktree_path=str(worktree),
        remote_url=str(remote_bare),
        gitlab_project_path="mall-core/shop-web",
        source_branch="+main",
        target_branch="main",
        tested_commit_sha=head_sha,
        mr_title="t",
        mr_description="d",
    )
    with pytest.raises(DeliverySafetyError, match="禁止强制"):
        svc.push_branch(force_req)
