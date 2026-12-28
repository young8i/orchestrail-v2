"""GitDeliveryPort 抽象接口与交付请求/结果值对象（严禁暴露 Merge 或部署能力，符合 V2-019）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from orchestrail_v2.domain.models import DeliveryEffectKeys, DeliveryMode, RepoDeliveryStatus


@dataclass(frozen=True)
class RepoDeliveryRequest:
    delivery_id: str
    task_id: str
    revision_id: str
    repo_key: str
    worktree_path: str
    remote_url: str
    gitlab_project_path: str
    source_branch: str
    target_branch: str
    tested_commit_sha: str
    mr_title: str
    mr_description: str
    mode: DeliveryMode = DeliveryMode.REAL
    frozen_target_head: str | None = None

    @property
    def effect_keys(self) -> DeliveryEffectKeys:
        return DeliveryEffectKeys.build(
            delivery_id=self.delivery_id,
            repo_key=self.repo_key,
            source_branch=self.source_branch,
            target_branch=self.target_branch,
            tested_commit_sha=self.tested_commit_sha,
        )


@dataclass(frozen=True)
class RepoDeliveryResult:
    repo_key: str
    mode: DeliveryMode
    status: RepoDeliveryStatus
    effect_key: str
    tested_commit_sha: str
    remote_head_sha: str | None = None
    mr_ref: str | None = None
    mr_url: str | None = None
    merge_state: str = "UNKNOWN"
    detail: str = ""
    real_remote_writes: int = 0


class GitDeliveryPort(Protocol):
    """V2 内置交付端口：仅支持预检、非强推 Push、创建/更新 MR、远端只读对账与合并状态刷新。"""

    def fetch_branch_head(self, project: str, branch: str, *, repo_key: str) -> str | None: ...
    def inspect_previous_mr(self, project: str, branch: str, *, repo_key: str) -> list[dict]: ...
    def push_branch(self, req: RepoDeliveryRequest) -> RepoDeliveryResult: ...

    def upsert_mr(self, req: RepoDeliveryRequest) -> RepoDeliveryResult: ...

    def reconcile_repo(self, req: RepoDeliveryRequest) -> RepoDeliveryResult: ...

    def fetch_mr_observation(self, gitlab_project_path: str, mr_iid: int) -> dict[str, str]: ...
