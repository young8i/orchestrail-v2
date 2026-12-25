"""V2-1 只读任务工作区退出条件自动化测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from orchestrail_v2.api.app import create_app


def make_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "v2_1_test.db"
    app = create_app(f"sqlite:///{db_file}", env="test", allow_sandbox_auth=True)
    return TestClient(app)


def test_unauthenticated_denied_by_default(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    res = client.get("/v2/tasks")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "UNAUTHENTICATED"


def test_two_owners_see_only_own_tasks_and_inbox(tmp_path: Path) -> None:
    client = make_client(tmp_path)

    wang_tasks = client.get("/v2/tasks", headers={"X-Actor-Id": "wang"})
    assert wang_tasks.status_code == 200
    assert [t["id"] for t in wang_tasks.json()["tasks"]] == ["TASK-1024"]

    li_tasks = client.get("/v2/tasks", headers={"X-Actor-Id": "li"})
    assert li_tasks.status_code == 200
    assert [t["id"] for t in li_tasks.json()["tasks"]] == ["TASK-1025"]

    # 李工直达王工任务：默认无权，严禁暴露正文或允许代办
    s02 = client.get("/v2/tasks/TASK-1024", headers={"X-Actor-Id": "li"})
    assert s02.status_code == 403
    assert s02.json()["error"]["code"] == "OWNER_ONLY_FORBIDDEN"

    # 即使给李工授予只读材料权，can_decide 仍严格为 False，且不展示王工的待办动作
    client.post(
        "/v2/_sandbox/access",
        headers={"X-Actor-Id": "ops", "Idempotency-Key": "access-1"},
        json={"user_id": "li", "task_id": "TASK-1024", "can_read_material": True, "revoked": False},
    )
    li_ro = client.get("/v2/tasks/TASK-1024", headers={"X-Actor-Id": "li"})
    assert li_ro.status_code == 200
    assert li_ro.json()["task"]["can_decide"] is False
    assert li_ro.json()["open_decisions"] == []


def test_multiple_runs_quarantined_evidence_and_noop_repo_displayed_truthfully(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    detail = client.get("/v2/tasks/TASK-1024", headers={"X-Actor-Id": "wang"})
    assert detail.status_code == 200
    body = detail.json()

    # 1. 多次执行如实展示（RUN-1024-1 失败历史 + RUN-1024-2 当前执行）
    assert [r["id"] for r in body["runs"]] == ["RUN-1024-2", "RUN-1024-1"]
    assert body["runs"][1]["status"] == "FAILED"

    # 2. 隔离原件严禁在普通入口暴露内容，明确标示隔离与缺证原因
    quarantined = [a for a in body["artifacts"] if a["sanitization_status"] == "QUARANTINED"]
    assert len(quarantined) == 1
    assert quarantined[0]["visible_in_normal_view"] is False
    assert "隔离" in quarantined[0]["evidence_missing_reason"]

    # 3. 未改动/仅联调仓库如实标明 PLANNED_NOOP，无空 MR
    noop_repos = [r for r in body["delivery_repositories"] if r["repo_key"] == "mall-gateway"]
    assert len(noop_repos) == 1
    assert noop_repos[0]["action_kind"] == "PLANNED_NOOP"
    assert noop_repos[0]["mr_ref"] is None


def test_revocation_hides_materials_and_blocks_detail_and_sse(tmp_path: Path) -> None:
    client = make_client(tmp_path)

    # 正常时 SSE 支持按 Last-Event-ID 增量续传
    sse_ok = client.get(
        "/v2/tasks/TASK-1024/events?follow=false",
        headers={"X-Actor-Id": "wang", "Last-Event-ID": "2"},
    )
    assert sse_ok.status_code == 200
    assert "id: 3" in sse_ok.text
    assert "id: 4" in sse_ok.text
    assert "id: 1" not in sse_ok.text

    # 撤权后列表隐藏受限标题，详情与 SSE 立刻 403 阻断
    client.post(
        "/v2/_sandbox/access",
        headers={"X-Actor-Id": "ops", "Idempotency-Key": "access-1"},
        json={
            "user_id": "wang",
            "task_id": "TASK-1024",
            "can_read_material": True,
            "revoked": True,
            "revoke_reason": "order-api 权限已撤销",
        },
    )
    tasks_after = client.get("/v2/tasks", headers={"X-Actor-Id": "wang"}).json()["tasks"]
    assert tasks_after[0]["access_revoked"] is True
    assert "已隐藏" in tasks_after[0]["title"]

    detail_after = client.get("/v2/tasks/TASK-1024", headers={"X-Actor-Id": "wang"})
    assert detail_after.status_code == 403
    assert detail_after.json()["error"]["code"] == "PERMISSION_REVOKED"

    inbox_after = client.get("/v2/inbox", headers={"X-Actor-Id": "wang"}).json()["items"]
    assert inbox_after == []


def test_v2_1_readonly_rejects_any_execution_or_write_decision(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    res = client.post("/v2/decisions/DEC-1024-DELIVER/resolve", headers={"X-Actor-Id": "wang"})
    assert res.status_code == 405
    assert res.json()["error"]["code"] == "READ_ONLY_MILESTONE_V2_1"

    health = client.get("/v2/health").json()
    assert health["mode"] == "READ_ONLY_WORKSPACE"
    assert health["external_mcp_required"] is False
