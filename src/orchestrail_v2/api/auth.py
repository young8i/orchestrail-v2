"""单人归属与逐项材料实时鉴权（遵循 V2-036 / V2-075 / V2-102）。"""

from __future__ import annotations

from fastapi import Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from orchestrail_v2.persistence.models import TaskRow, UserAccessRow


KNOWN_USERS: dict[str, dict[str, str]] = {
    "wang": {"id": "wang", "name": "王工", "dept": "订单交易组"},
    "li": {"id": "li", "name": "李工", "dept": "订单交易组"},
}


def get_current_actor(x_actor_id: str | None = Header(default=None, alias="X-Actor-Id")) -> dict[str, str]:
    """V2-1 本地联调使用显式 X-Actor-Id 头（后续接入 OAuth HttpOnly Session，未提供默认拒绝）。"""
    if not x_actor_id or x_actor_id not in KNOWN_USERS:
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHENTICATED", "message": "缺少有效登录身份，默认拒绝访问"},
        )
    return KNOWN_USERS[x_actor_id]


def assert_task_read_access(session: Session, actor_id: str, task_id: str) -> tuple[TaskRow, bool]:
    """核验当前身份对任务正文的读取权与业务决定权；无权或撤权立刻阻断且不暴露正文。"""
    task = session.scalar(select(TaskRow).where(TaskRow.id == task_id))
    if task is None:
        raise HTTPException(status_code=404, detail={"code": "TASK_NOT_FOUND", "message": "任务不存在"})

    access = session.scalar(
        select(UserAccessRow).where(
            UserAccessRow.user_id == actor_id,
            UserAccessRow.task_id == task_id,
        )
    )
    if access is not None and access.revoked:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "PERMISSION_REVOKED",
                "message": access.revoke_reason or "权限已撤销，受限正文、证据与内部地址已隐藏",
            },
        )
    if access is None or not access.can_read_material:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "OWNER_ONLY_FORBIDDEN",
                "message": f"该任务由 {task.owner_name} 独立负责，未授权访问正文或代办",
            },
        )
    can_decide = task.owner_user_id == actor_id
    return task, can_decide
