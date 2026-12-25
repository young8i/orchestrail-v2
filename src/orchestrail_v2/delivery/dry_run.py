"""模拟交付适配器（物理零网络、零凭据、零远端写入，满足 V2-086 / S23）。"""

from __future__ import annotations

from orchestrail_v2.delivery.port import RepoDeliveryRequest, RepoDeliveryResult
from orchestrail_v2.domain.models import DeliveryMode, RepoDeliveryStatus


class DryRunDeliveryAdapter:
    """不注入任何 Git 凭据或 HTTP 客户端，确保模拟交付物理上零真实远端写入。"""

    def push_branch(self, req: RepoDeliveryRequest) -> RepoDeliveryResult:
        return RepoDeliveryResult(
            repo_key=req.repo_key,
            mode=DeliveryMode.SIMULATION,
            status=RepoDeliveryStatus.SIMULATED,
            effect_key=req.effect_keys.push_key,
            tested_commit_sha=req.tested_commit_sha,
            detail="模拟推送完成：零真实远端写入，不创建分支或 MR，不进入正式验收。",
            real_remote_writes=0,
        )

    def upsert_mr(self, req: RepoDeliveryRequest) -> RepoDeliveryResult:
        return RepoDeliveryResult(
            repo_key=req.repo_key,
            mode=DeliveryMode.SIMULATION,
            status=RepoDeliveryStatus.SIMULATED,
            effect_key=req.effect_keys.mr_key,
            tested_commit_sha=req.tested_commit_sha,
            mr_ref=None,
            mr_url=None,
            merge_state="SIMULATED_NO_MR",
            detail="模拟模式禁止创建真实 MR，不可计入成功交付。",
            real_remote_writes=0,
        )

    def reconcile_repo(self, req: RepoDeliveryRequest) -> RepoDeliveryResult:
        return self.upsert_mr(req)

    def fetch_mr_observation(self, gitlab_project_path: str, mr_iid: int) -> dict[str, str]:
        return {"mode": "SIMULATION", "merge_state": "SIMULATED_NO_MR"}
