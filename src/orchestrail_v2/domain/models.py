"""Orchestrail V2 纯领域枚举与核心值对象。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class RunStatus(StrEnum):
    PLANNING = "PLANNING"
    WAITING_PLAN = "WAITING_PLAN"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    CANCELLING = "CANCELLING"
    STOP_UNKNOWN = "STOP_UNKNOWN"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


ACTIVE_RUN_STATUSES: frozenset[str] = frozenset(
    {
        RunStatus.PLANNING.value,
        RunStatus.WAITING_PLAN.value,
        RunStatus.RUNNING.value,
        RunStatus.PAUSED.value,
        RunStatus.CANCELLING.value,
        RunStatus.STOP_UNKNOWN.value,
    }
)


class DeliveryMode(StrEnum):
    SIMULATION = "SIMULATION"
    REAL = "REAL"


class RepoActionKind(StrEnum):
    CREATE_MR = "CREATE_MR"
    UPDATE_MR = "UPDATE_MR"
    PLANNED_NOOP = "PLANNED_NOOP"


class RepoDeliveryStatus(StrEnum):
    PENDING = "PENDING"
    PUSHED = "PUSHED"
    MR_VERIFIED = "MR_VERIFIED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    NOOP = "NOOP"
    SIMULATED = "SIMULATED"


class SanitizationStatus(StrEnum):
    CLEAN = "CLEAN"
    QUARANTINED = "QUARANTINED"
    REPLACED = "REPLACED"


@dataclass(frozen=True)
class DeliveryEffectKeys:
    """逐仓稳定副作用幂等键（防止跨入口或故障恢复产生重复推送/MR）。"""

    push_key: str
    mr_key: str

    @classmethod
    def build(
        cls,
        *,
        delivery_id: str,
        repo_key: str,
        source_branch: str,
        target_branch: str,
        tested_commit_sha: str,
    ) -> "DeliveryEffectKeys":
        return cls(
            push_key=f"push:{delivery_id}:{repo_key}:{tested_commit_sha}",
            mr_key=f"mr:{delivery_id}:{repo_key}:{source_branch}:{target_branch}:{tested_commit_sha}",
        )
