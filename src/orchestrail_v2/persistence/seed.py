"""V2-1 只读工作区种子数据（王工 TASK-1024 双仓含多执行/失败复测/缺证与未改动仓 + 李工 TASK-1025 单仓）。"""

from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from orchestrail_v2.persistence.models import (
    ArtifactRow,
    DecisionRow,
    DeliveryRepoRow,
    DeliveryRow,
    ProjectRoleRow,
    ProjectRow,
    TaskRevisionRow,
    TaskRow,
    TaskRunRow,
    TaskTimelineEventRow,
    UserAccessRow,
    UserRow,
    utcnow,
)


def seed_v2_1_demo_data(session: Session, *, projects_only=False) -> None:
    """幂等写入两张示例任务，完整覆盖 V2-1 退出条件：
    - 两人各自仅见本人任务与待办；
    - 如实展示多次执行、失败与复测、未改动/仅联调仓库及缺失/隔离证据。
    """
    if session.bind.dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(10241025)"))
    if session.scalar(select(ProjectRow.id).where(ProjectRow.id == "mall-core")) is not None:
        return

    session.add(
        ProjectRow(
            id="mall-core",
            org_id="org-1",
            name="核心商城项目",
            admission={
                scope: {u: ["order-api", "shop-web"] for u in ("wang", "li")}
                for scope in ("write", "deliver", "accept")
            },
            policy_version="policy-v2.4",
            readiness_status="READY",
            repos_json=json.dumps(
                [
                    {
                        "repo_key": "shop-web",
                        "baseline": "sandbox-shop-web-1",
                        "target_branch": "main",
                        "node": "runner-sh-02",
                        "status": "READY",
                    },
                    {
                        "repo_key": "order-api",
                        "baseline": "sandbox-order-api-1",
                        "target_branch": "main",
                        "node": "runner-sh-02",
                        "status": "READY",
                    },
                    {
                        "repo_key": "mall-gateway",
                        "target_branch": "main",
                        "node": "runner-sh-02",
                        "status": "INTEGRATION_ONLY",
                    },
                ],
                ensure_ascii=False,
            ),
            checks_json=json.dumps(
                [
                    {"name": "自动化测试（Ego 浏览器）", "kind": "MANDATORY", "enabled": True},
                    {"name": "独立 Agent 代码审查", "kind": "MANDATORY", "enabled": True},
                    {"name": "本人确认整单交付与亲自验收", "kind": "MANDATORY", "enabled": True},
                    {"name": "跨仓接口契约静态校验", "kind": "PROJECT_OPTIONAL", "enabled": True},
                ],
                ensure_ascii=False,
            ),
        )
    )

    roles = {
        "wang": ["DEVELOPER"],
        "li": ["DEVELOPER"],
        "ops": ["OPS"],
        "security": ["INDEPENDENT_SECURITY"],
        "audit": ["AUDITOR"],
        "manager": ["PROJECT_MANAGER", "PROJECT_POLICY_ADMIN"],
        "admin": ["PLATFORM_ADMIN"],
    }
    for user in roles:
        session.add(
            UserRow(
                id=user,
                name={"wang": "王工", "li": "李工"}.get(user, user),
                email=user + "@corp.internal",
                dept="订单交易组",
                org_id="org-1",
            )
        )
    session.flush()
    for user, names in roles.items():
        for role in names:
            session.add(ProjectRoleRow(user_id=user, project_id="mall-core", role=role))
    session.flush()
    if projects_only:
        session.commit()
        return
    # 王工 TASK-1024（含两次执行：RUN-01 失败重做，RUN-02 首次 A3 失败→自动修复 1/3 复测通过，含隔离证据与仅联调仓库）
    session.add(
        TaskRow(
            id="TASK-1024",
            org_id="org-1",
            project_id="mall-core",
            owner_user_id="wang",
            owner_name="王工",
            title="订单列表按完整订单号精确查询",
            external_source="JIRA-4812（订单搜索与导出优化）",
            current_revision_id="REV-1024-1",
            active_run_id="RUN-1024-2",
            state_version=8,
            stage_label="待确认整单交付",
            closure_state="OPEN",
        )
    )
    session.flush()
    session.add(
        TaskRevisionRow(
            id="REV-1024-1",
            task_id="TASK-1024",
            revision_no=1,
            goal="输入完整订单号仅返回精确匹配记录，区分空结果与服务异常，清空条件恢复默认列表第一页",
            pinned_policy_release_id="policy-v2.4",
            fix_rounds_used=1,
            fix_rounds_limit=3,
            acceptance_criteria_json=json.dumps(
                [
                    {
                        "id": "A1",
                        "title": "输入完整订单号只返回该订单",
                        "status": "PASS",
                        "evidence": "前后端断言与跨仓接口审查通过",
                    },
                    {
                        "id": "A2",
                        "title": "区分“未找到订单”与“查询服务异常”",
                        "status": "PASS",
                        "evidence": "原件含明文手机号已隔离，已补采合格脱敏副本",
                    },
                    {
                        "id": "A3",
                        "title": "清空条件后恢复默认列表第一页",
                        "status": "PASS",
                        "evidence": "首轮失败 → 自动修复 1/3 后完整复测通过",
                    },
                ],
                ensure_ascii=False,
            ),
        )
    )
    session.flush()
    session.add_all(
        [
            TaskRunRow(
                id="RUN-1024-1",
                task_id="TASK-1024",
                revision_id="REV-1024-1",
                run_no=1,
                node_id="runner-sh-02",
                status="FAILED",
                attempt_fence_token=1,
                summary="首次执行因测试环境数据库镜像损坏中断且安全结束，历史保留供追溯。",
            ),
            TaskRunRow(
                id="RUN-1024-2",
                task_id="TASK-1024",
                revision_id="REV-1024-1",
                run_no=2,
                node_id="runner-sh-02",
                status="RUNNING",
                attempt_fence_token=3,
                summary="重做执行：首次测试 A3 失败，完成第 1/3 轮自动修复并全量复测、独立审查通过。",
            ),
        ]
    )
    session.flush()
    session.add(
        DecisionRow(
            org_id="org-1",
            id="DEC-1024-DELIVER",
            task_id="TASK-1024",
            revision_id="REV-1024-1",
            run_id="RUN-1024-2",
            owner_user_id="wang",
            decision_type="DELIVERY_CONFIRM",
            title="一次确认整单交付两个仓库（shop-web + order-api）",
            todo_version=2,
            status="OPEN",
            binding_hash="sha256:a31f02c-87ca410-policy-v2.4",
        )
    )
    session.flush()
    session.add_all(
        [
            ArtifactRow(
                org_id="org-1",
                user_access_until=utcnow() + timedelta(days=30),
                id="ART-1024-FAIL-1",
                task_id="TASK-1024",
                revision_id="REV-1024-1",
                run_id="RUN-1024-2",
                kind="TEST_REPORT",
                title="首次自动化测试报告（A3 失败记录）",
                tested_commits_hash="a31f02c-pre+87ca410",
                sanitization_status="CLEAN",
                summary="A3 清空条件后仍携带上一次订单号参数，已保留失败记录并触发第 1/3 轮自动修复。",
            ),
            ArtifactRow(
                org_id="org-1",
                user_access_until=utcnow() + timedelta(days=30),
                id="ART-1024-QUAR-1",
                task_id="TASK-1024",
                revision_id="REV-1024-1",
                run_id="RUN-1024-2",
                kind="SCREENSHOT_RAW",
                title="A2 首次截图原件（已隔离）",
                tested_commits_hash="a31f02c+87ca410",
                sanitization_status="QUARANTINED",
                summary="禁止在普通入口展示原件。",
                evidence_missing_reason="原件含明文手机号，已物理隔离至受限桶并按原版补采合格副本。",
            ),
            ArtifactRow(
                org_id="org-1",
                user_access_until=utcnow() + timedelta(days=30),
                id="ART-1024-PASS-2",
                task_id="TASK-1024",
                revision_id="REV-1024-1",
                run_id="RUN-1024-2",
                kind="TEST_REPORT",
                title="修复后全量复测与脱敏合格副本报告",
                tested_commits_hash="a31f02c+87ca410",
                sanitization_status="CLEAN",
                summary="A1–A3 全部通过，手机号已遮蔽为 138****4921 并经复查合格。",
            ),
        ]
    )
    session.flush()
    session.add(
        DeliveryRow(
            id="DEL-1024-1",
            run_id="RUN-1024-2",
            decision_id="DEC-1024-DELIVER",
            mode="REAL",
            binding_hash="sha256:a31f02c-87ca410-policy-v2.4",
        )
    )
    session.flush()
    session.add_all(
        [
            DeliveryRepoRow(
                id="DREPO-1024-WEB",
                delivery_id="DEL-1024-1",
                task_id="TASK-1024",
                revision_id="REV-1024-1",
                mode="REAL",
                repo_key="shop-web",
                action_kind="CREATE_MR",
                tested_commit="a31f02c",
                target_branch="main",
                mr_ref=None,
                mr_url=None,
                repo_status="PENDING",
                merge_state="NOT_DELIVERED",
                summary="提交完整订单号，清空条件时重置页码",
            ),
            DeliveryRepoRow(
                id="DREPO-1024-API",
                delivery_id="DEL-1024-1",
                task_id="TASK-1024",
                revision_id="REV-1024-1",
                mode="REAL",
                repo_key="order-api",
                action_kind="CREATE_MR",
                tested_commit="87ca410",
                target_branch="main",
                mr_ref=None,
                mr_url=None,
                repo_status="PENDING",
                merge_state="NOT_DELIVERED",
                summary="按完整订单号精确匹配，避免搜 1001 返回 10010",
            ),
            DeliveryRepoRow(
                id="DREPO-1024-GW",
                delivery_id="DEL-1024-1",
                task_id="TASK-1024",
                revision_id="REV-1024-1",
                mode="REAL",
                repo_key="mall-gateway",
                action_kind="PLANNED_NOOP",
                tested_commit="2c11f90",
                target_branch="main",
                mr_ref=None,
                mr_url=None,
                repo_status="NOOP",
                merge_state="NOOP",
                summary="按方案无需改动（仅联调只读依赖），不创建空 MR",
            ),
        ]
    )
    session.flush()
    session.add_all(
        [
            TaskTimelineEventRow(
                id="EV-1024-1",
                task_id="TASK-1024",
                run_id="RUN-1024-1",
                task_sequence=1,
                tag="失败",
                title="首次执行 RUN-1024-1 因测试环境异常结束",
                detail="未发出外部写入，环境修复后本人发起重做。",
                occurred_at="2026-12-25T09:40:00Z",
            ),
            TaskTimelineEventRow(
                id="EV-1024-2",
                task_id="TASK-1024",
                run_id="RUN-1024-2",
                task_sequence=2,
                tag="失败",
                title="RUN-1024-2 首次自动测试发现 A3 失败",
                detail="清空条件后仍保留旧订单号，触发第 1/3 轮自动修复。",
                occurred_at="2026-12-25T10:12:00Z",
            ),
            TaskTimelineEventRow(
                id="EV-1024-3",
                task_id="TASK-1024",
                run_id="RUN-1024-2",
                task_sequence=3,
                tag="复测",
                title="自动修复第 1/3 轮复测通过并补采脱敏副本",
                detail="A1–A3 全部通过；A2 含明文手机号原件已隔离，补采脱敏副本复查通过。",
                occurred_at="2026-12-25T10:21:00Z",
            ),
            TaskTimelineEventRow(
                id="EV-1024-4",
                task_id="TASK-1024",
                run_id="RUN-1024-2",
                task_sequence=4,
                tag="审查",
                title="独立 Agent 代码审查通过，生成待确认交付待办",
                detail="覆盖 shop-web@a31f02c 与 order-api@87ca410，等待王工一次确认整单交付。",
                occurred_at="2026-12-25T10:28:00Z",
            ),
        ]
    )

    # 李工 TASK-1025（同源显式拆单，已交付 MR !89 待本人验收）
    session.flush()
    session.add(
        TaskRow(
            id="TASK-1025",
            org_id="org-1",
            project_id="mall-core",
            owner_user_id="li",
            owner_name="李工",
            title="导出当前筛选结果（订单列表 CSV）",
            external_source="JIRA-4812（同源显式拆单：导出独立交付）",
            current_revision_id="REV-1025-1",
            active_run_id="RUN-1025-1",
            state_version=4,
            stage_label="待用户验收",
            closure_state="OPEN",
        )
    )
    session.flush()
    session.add(
        TaskRevisionRow(
            id="REV-1025-1",
            task_id="TASK-1025",
            revision_no=1,
            goal="仅导出当前筛选命中订单并自动脱敏客户手机号",
            pinned_policy_release_id="policy-v2.4",
            fix_rounds_used=0,
            fix_rounds_limit=3,
            acceptance_criteria_json=json.dumps(
                [
                    {
                        "id": "A1",
                        "title": "仅导出当前筛选命中的订单行",
                        "status": "PASS",
                        "evidence": "分页导出断言通过",
                    },
                    {
                        "id": "A2",
                        "title": "导出文件自动遮蔽手机号中间四位",
                        "status": "PASS",
                        "evidence": "脱敏正则检查通过",
                    },
                ],
                ensure_ascii=False,
            ),
        )
    )
    session.flush()
    session.add(
        TaskRunRow(
            id="RUN-1025-1",
            task_id="TASK-1025",
            revision_id="REV-1025-1",
            run_no=1,
            node_id="runner-sh-02",
            status="RUNNING",
            attempt_fence_token=1,
            summary="自动化测试与独立审查一次通过，内置交付服务已核实 MR !89，等待李工亲自验收。",
        )
    )
    session.flush()
    session.add(
        DecisionRow(
            org_id="org-1",
            id="DEC-1025-ACCEPT",
            task_id="TASK-1025",
            revision_id="REV-1025-1",
            run_id="RUN-1025-1",
            owner_user_id="li",
            decision_type="OWNER_ACCEPTANCE",
            title="亲自试用订单导出并作出验收决定",
            todo_version=1,
            status="OPEN",
            binding_hash="sha256:c94e11b-mr89",
        )
    )
    session.flush()
    session.add(
        ArtifactRow(
            org_id="org-1",
            user_access_until=utcnow() + timedelta(days=30),
            id="ART-1025-PASS-1",
            task_id="TASK-1025",
            revision_id="REV-1025-1",
            run_id="RUN-1025-1",
            kind="TEST_REPORT",
            title="订单导出自动化测试报告",
            tested_commits_hash="c94e11b",
            sanitization_status="CLEAN",
            summary="A1–A2 一次通过，无原件隔离。",
        )
    )
    session.flush()
    session.add(
        DeliveryRow(
            id="DEL-1025-1",
            run_id="RUN-1025-1",
            decision_id="DEC-1025-ACCEPT",
            mode="REAL",
            binding_hash="sha256:c94e11b-mr89",
        )
    )
    session.flush()
    session.add(
        DeliveryRepoRow(
            id="DREPO-1025-API",
            delivery_id="DEL-1025-1",
            task_id="TASK-1025",
            revision_id="REV-1025-1",
            mode="REAL",
            repo_key="order-api",
            action_kind="CREATE_MR",
            tested_commit="c94e11b",
            target_branch="main",
            mr_ref="!89",
            mr_url="https://gitlab.internal/mall-core/order-api/-/merge_requests/89",
            repo_status="MR_VERIFIED",
            merge_state="OPENED",
            summary="新增按当前筛选条件分页流式导出接口，保留字段脱敏",
        )
    )
    session.flush()
    session.add(
        TaskTimelineEventRow(
            id="EV-1025-1",
            task_id="TASK-1025",
            run_id="RUN-1025-1",
            task_sequence=1,
            tag="已交付",
            title="内置交付服务已推送分支并核实 MR !89",
            detail="受测提交 c94e11b 已与远端核实一致，等待李工亲自验收。",
            occurred_at="2026-12-25T10:19:00Z",
        )
    )

    session.flush()
    session.add_all(
        [
            UserAccessRow(
                user_id="wang", task_id="TASK-1024", can_read_material=True, revoked=False
            ),
            UserAccessRow(user_id="li", task_id="TASK-1025", can_read_material=True, revoked=False),
            UserAccessRow(
                user_id="li", task_id="TASK-1024", can_read_material=False, revoked=False
            ),
            UserAccessRow(
                user_id="wang", task_id="TASK-1025", can_read_material=False, revoked=False
            ),
        ]
    )
    session.commit()
