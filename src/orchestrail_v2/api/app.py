"""Orchestrail V2-1 只读任务工作区 FastAPI 控制面应用。

V2-1 退出约束：
1. 两人各自仅见本人任务、待办、报告、历史执行与逐仓结果；
2. 多次执行、失败与复测、未改动仓库（PLANNED_NOOP）及隔离/缺失证据均如实展示；
3. 严禁任何只读操作触发执行启动、Agent 改码或真实外部仓库写入。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from orchestrail_v2.api.auth import assert_task_read_access, get_current_actor
from orchestrail_v2.api.events import InvalidationBroker, format_sse_frame
from orchestrail_v2.persistence.models import (
    ArtifactRow,
    Base,
    DecisionRow,
    DeliveryRepoRow,
    ProjectRow,
    TaskRevisionRow,
    TaskRow,
    TaskRunRow,
    TaskTimelineEventRow,
    UserAccessRow,
)
from orchestrail_v2.persistence.seed import seed_v2_1_demo_data


class AccessToggleRequest(BaseModel):
    user_id: str
    task_id: str
    can_read_material: bool
    revoked: bool
    revoke_reason: str | None = None


def create_app(database_url: str = "sqlite:///./orchestrail_v2_1.db") -> FastAPI:
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    engine = create_engine(database_url, connect_args=connect_args, future=True)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with session_factory() as init_sess:
        seed_v2_1_demo_data(init_sess)

    broker = InvalidationBroker()
    app = FastAPI(title="Orchestrail V2-1 Read-Only Workspace API", version="0.1.0")
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.broker = broker

    def get_db():
        with session_factory() as sess:
            yield sess

    @app.get("/", response_class=HTMLResponse)
    def serve_web() -> HTMLResponse:
        web_file = Path(__file__).resolve().parent.parent / "web" / "index.html"
        return HTMLResponse(web_file.read_text(encoding="utf-8"))

    @app.get("/v2/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "milestone": "V2-1",
            "mode": "READ_ONLY_WORKSPACE",
            "git_delivery_integration": "BUILTIN_CONTROLLED_GIT_AND_GITLAB_API",
            "external_mcp_required": False,
        }

    @app.get("/v2/inbox")
    def get_inbox(
        actor: dict[str, str] = Depends(get_current_actor),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        """仅返回本人名下、且当前未撤权的待办（单人负责制）。"""
        rows = db.scalars(
            select(DecisionRow)
            .where(DecisionRow.owner_user_id == actor["id"], DecisionRow.status == "OPEN")
            .order_by(DecisionRow.id)
        ).all()
        items: list[dict[str, Any]] = []
        for dec in rows:
            access = db.scalar(
                select(UserAccessRow).where(
                    UserAccessRow.user_id == actor["id"], UserAccessRow.task_id == dec.task_id
                )
            )
            if access is None or access.revoked or not access.can_read_material:
                continue
            task = db.scalar(select(TaskRow).where(TaskRow.id == dec.task_id))
            items.append(
                {
                    "decision_id": dec.id,
                    "task_id": dec.task_id,
                    "task_title": task.title if task else "",
                    "revision_id": dec.revision_id,
                    "run_id": dec.run_id,
                    "decision_type": dec.decision_type,
                    "title": dec.title,
                    "todo_version": dec.todo_version,
                    "binding_hash": dec.binding_hash,
                    "readonly_phase_note": "V2-1 只读阶段仅展示待办，不执行写入动作",
                }
            )
        return {"actor": actor, "items": items}

    @app.get("/v2/tasks")
    def list_my_tasks(
        actor: dict[str, str] = Depends(get_current_actor),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        """普通任务列表严格限定为当前登录人本人负责的任务。"""
        tasks = db.scalars(
            select(TaskRow).where(TaskRow.owner_user_id == actor["id"]).order_by(TaskRow.id)
        ).all()
        result: list[dict[str, Any]] = []
        for t in tasks:
            access = db.scalar(
                select(UserAccessRow).where(UserAccessRow.user_id == actor["id"], UserAccessRow.task_id == t.id)
            )
            revoked = bool(access and access.revoked)
            rev = db.scalar(select(TaskRevisionRow).where(TaskRevisionRow.id == t.current_revision_id))
            runs_count = len(db.scalars(select(TaskRunRow.id).where(TaskRunRow.task_id == t.id)).all())
            result.append(
                {
                    "id": t.id,
                    "project_id": t.project_id,
                    "owner_user_id": t.owner_user_id,
                    "owner_name": t.owner_name,
                    "title": "[权限已撤销 · 受限内容已隐藏]" if revoked else t.title,
                    "external_source": "[已隐藏]" if revoked else t.external_source,
                    "current_revision_id": t.current_revision_id,
                    "stage_label": "权限撤销 · 受阻" if revoked else t.stage_label,
                    "state_version": t.state_version,
                    "runs_count": runs_count,
                    "fix_rounds_used": rev.fix_rounds_used if rev else 0,
                    "fix_rounds_limit": rev.fix_rounds_limit if rev else 3,
                    "access_revoked": revoked,
                }
            )
        return {"actor": actor, "tasks": result}

    @app.get("/v2/tasks/{task_id}")
    def get_task_detail(
        task_id: str,
        actor: dict[str, str] = Depends(get_current_actor),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        """按实时权限聚合任务、版本、历史执行、脱敏/隔离证据与逐仓结果。"""
        task, can_decide = assert_task_read_access(db, actor["id"], task_id)
        revision = db.scalar(select(TaskRevisionRow).where(TaskRevisionRow.id == task.current_revision_id))
        runs = db.scalars(
            select(TaskRunRow).where(TaskRunRow.task_id == task.id).order_by(TaskRunRow.run_no.desc())
        ).all()
        decisions = db.scalars(
            select(DecisionRow).where(DecisionRow.task_id == task.id, DecisionRow.status == "OPEN")
        ).all()
        artifacts = db.scalars(
            select(ArtifactRow).where(ArtifactRow.task_id == task.id).order_by(ArtifactRow.id)
        ).all()
        deliveries = db.scalars(
            select(DeliveryRepoRow).where(DeliveryRepoRow.task_id == task.id).order_by(DeliveryRepoRow.id)
        ).all()

        # 普通入口严格不返回 QUARANTINED 原件正文，仅返回合规说明与缺证状态
        safe_artifacts = []
        for a in artifacts:
            if a.sanitization_status == "QUARANTINED":
                safe_artifacts.append(
                    {
                        "id": a.id,
                        "run_id": a.run_id,
                        "kind": a.kind,
                        "title": a.title,
                        "sanitization_status": "QUARANTINED",
                        "visible_in_normal_view": False,
                        "summary": "原始材料已隔离，普通入口不可查看或下载。",
                        "evidence_missing_reason": a.evidence_missing_reason,
                    }
                )
            else:
                safe_artifacts.append(
                    {
                        "id": a.id,
                        "run_id": a.run_id,
                        "kind": a.kind,
                        "title": a.title,
                        "tested_commits_hash": a.tested_commits_hash,
                        "sanitization_status": a.sanitization_status,
                        "visible_in_normal_view": True,
                        "summary": a.summary,
                    }
                )

        return {
            "task": {
                "id": task.id,
                "project_id": task.project_id,
                "owner_user_id": task.owner_user_id,
                "owner_name": task.owner_name,
                "title": task.title,
                "external_source": task.external_source,
                "stage_label": task.stage_label,
                "state_version": task.state_version,
                "can_decide": can_decide,
                "readonly_workspace_only": True,
            },
            "revision": {
                "id": revision.id,
                "revision_no": revision.revision_no,
                "goal": revision.goal,
                "pinned_policy_release_id": revision.pinned_policy_release_id,
                "fix_rounds_used": revision.fix_rounds_used,
                "fix_rounds_limit": revision.fix_rounds_limit,
                "acceptance_criteria": json.loads(revision.acceptance_criteria_json),
            }
            if revision
            else None,
            "runs": [
                {
                    "id": r.id,
                    "run_no": r.run_no,
                    "node_id": r.node_id,
                    "status": r.status,
                    "attempt_fence_token": r.attempt_fence_token,
                    "summary": r.summary,
                }
                for r in runs
            ],
            "open_decisions": [
                {
                    "id": d.id,
                    "decision_type": d.decision_type,
                    "title": d.title,
                    "todo_version": d.todo_version,
                    "binding_hash": d.binding_hash,
                }
                for d in decisions
            ]
            if can_decide
            else [],
            "artifacts": safe_artifacts,
            "delivery_repositories": [
                {
                    "repo_key": dr.repo_key,
                    "mode": dr.mode,
                    "action_kind": dr.action_kind,
                    "tested_commit": dr.tested_commit,
                    "target_branch": dr.target_branch,
                    "mr_ref": dr.mr_ref,
                    "mr_url": dr.mr_url,
                    "repo_status": dr.repo_status,
                    "merge_state": dr.merge_state,
                    "summary": dr.summary,
                }
                for dr in deliveries
            ],
        }

    @app.get("/v2/tasks/{task_id}/timeline")
    def get_task_timeline(
        task_id: str,
        after_sequence: int = Query(default=0, ge=0),
        actor: dict[str, str] = Depends(get_current_actor),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        assert_task_read_access(db, actor["id"], task_id)
        events = db.scalars(
            select(TaskTimelineEventRow)
            .where(
                TaskTimelineEventRow.task_id == task_id,
                TaskTimelineEventRow.task_sequence > after_sequence,
            )
            .order_by(TaskTimelineEventRow.task_sequence.asc())
        ).all()
        return {
            "task_id": task_id,
            "events": [
                {
                    "id": e.id,
                    "run_id": e.run_id,
                    "task_sequence": e.task_sequence,
                    "tag": e.tag,
                    "title": e.title,
                    "detail": e.detail,
                    "occurred_at": e.occurred_at,
                }
                for e in events
            ],
        }

    @app.get("/v2/tasks/{task_id}/events")
    async def stream_task_events(
        task_id: str,
        follow: bool = Query(default=False),
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        actor: dict[str, str] = Depends(get_current_actor),
        db: Session = Depends(get_db),
    ) -> StreamingResponse:
        """按 task_sequence 续传的只读 SSE 流；权限撤销时推送无敏感正文的 PERMISSION_INVALIDATED。"""
        assert_task_read_access(db, actor["id"], task_id)
        after_seq = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else 0
        history = db.scalars(
            select(TaskTimelineEventRow)
            .where(
                TaskTimelineEventRow.task_id == task_id,
                TaskTimelineEventRow.task_sequence > after_seq,
            )
            .order_by(TaskTimelineEventRow.task_sequence.asc())
        ).all()

        async def event_gen() -> AsyncGenerator[str, None]:
            for e in history:
                yield format_sse_frame(
                    event_id=str(e.task_sequence),
                    event_name="timeline_event",
                    data={
                        "task_id": e.task_id,
                        "run_id": e.run_id,
                        "task_sequence": e.task_sequence,
                        "tag": e.tag,
                        "title": e.title,
                    },
                )
            if not follow:
                return
            q = broker.subscribe(actor["id"], task_id)
            try:
                while True:
                    try:
                        msg = await asyncio.wait_for(q.get(), timeout=15.0)
                        yield format_sse_frame(
                            event_id="invalidation",
                            event_name="permission_invalidated",
                            data=msg,
                        )
                        return
                    except TimeoutError:
                        yield ": heartbeat\n\n"
            finally:
                broker.unsubscribe(actor["id"], task_id, q)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @app.get("/v2/deliveries")
    def list_my_deliveries(
        actor: dict[str, str] = Depends(get_current_actor),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        tasks = db.scalars(select(TaskRow).where(TaskRow.owner_user_id == actor["id"])).all()
        allowed_ids = []
        for t in tasks:
            acc = db.scalar(
                select(UserAccessRow).where(UserAccessRow.user_id == actor["id"], UserAccessRow.task_id == t.id)
            )
            if acc and acc.can_read_material and not acc.revoked:
                allowed_ids.append(t.id)
        rows = (
            db.scalars(
                select(DeliveryRepoRow)
                .where(DeliveryRepoRow.task_id.in_(allowed_ids))
                .order_by(DeliveryRepoRow.task_id, DeliveryRepoRow.id)
            ).all()
            if allowed_ids
            else []
        )
        return {
            "actor": actor,
            "repositories": [
                {
                    "task_id": r.task_id,
                    "delivery_id": r.delivery_id,
                    "mode": r.mode,
                    "repo_key": r.repo_key,
                    "action_kind": r.action_kind,
                    "tested_commit": r.tested_commit,
                    "target_branch": r.target_branch,
                    "mr_ref": r.mr_ref,
                    "repo_status": r.repo_status,
                    "merge_state": r.merge_state,
                    "summary": r.summary,
                }
                for r in rows
            ],
        }

    @app.get("/v2/projects/{project_id}/readiness")
    def get_project_readiness(
        project_id: str,
        actor: dict[str, str] = Depends(get_current_actor),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        proj = db.scalar(select(ProjectRow).where(ProjectRow.id == project_id))
        if proj is None:
            raise HTTPException(status_code=404, detail={"code": "PROJECT_NOT_FOUND"})
        return {
            "project_id": proj.id,
            "name": proj.name,
            "policy_version": proj.policy_version,
            "readiness_status": proj.readiness_status,
            "repositories": json.loads(proj.repos_json),
            "checks": json.loads(proj.checks_json),
        }

    @app.post("/v2/decisions/{decision_id}/resolve")
    def reject_writes_in_v2_1(
        decision_id: str,
        actor: dict[str, str] = Depends(get_current_actor),
    ) -> None:
        """V2-1 只读阶段明确拒绝任何执行启动或对外写入决议。"""
        raise HTTPException(
            status_code=405,
            detail={
                "code": "READ_ONLY_MILESTONE_V2_1",
                "message": "当前处于 V2-1 只读任务工作区阶段，禁止启动执行或对外写入。",
            },
        )

    @app.post("/v2/_sandbox/access")
    def toggle_sandbox_access(
        body: AccessToggleRequest,
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        """仅用于 V2-1 本地联调撤权与只读权验证（触发无敏感正文 SSE 失效通知）。"""
        row = db.scalar(
            select(UserAccessRow).where(
                UserAccessRow.user_id == body.user_id,
                UserAccessRow.task_id == body.task_id,
            )
        )
        if row is None:
            row = UserAccessRow(
                user_id=body.user_id,
                task_id=body.task_id,
                can_read_material=body.can_read_material,
                revoked=body.revoked,
                revoke_reason=body.revoke_reason,
            )
            db.add(row)
        else:
            row.can_read_material = body.can_read_material
            row.revoked = body.revoked
            row.revoke_reason = body.revoke_reason
        db.commit()

        notified = 0
        if body.revoked:
            notified = broker.publish_invalidation(body.user_id, body.task_id, "PERMISSION_REVOKED")
        return {"updated": True, "sse_invalidations_sent": notified}

    return app


app = create_app()
