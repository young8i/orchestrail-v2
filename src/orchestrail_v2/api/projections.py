"""Task detail projections for the Wave 2 client. Do not expose diff bodies."""

from sqlalchemy import select
from orchestrail_v2.persistence import models as m
from . import engine as e, lab
from .tasks import repos
from .control import as_utc

KINDS = {
    "ADD_REPO": "ADD_REPO_CONFIRM",
    "BASELINE_CHANGED": "BASELINE_IMPACT_CONFIRM",
    "BUSINESS_IMPACT": "BIZ_IMPACT_CONFIRM",
    "APPROACH": "BIZ_IMPACT_CONFIRM",
}


def conflicts(paths, requested):
    result = []
    for path in paths:
        key, _, file = path.partition("/")
        result.append(
            dict(
                repo_key=key,
                file_path=file or ".",
                conflict_type="MERGE_CONFLICT" if key in requested else "OUT_OF_SCOPE",
                summary="交还时检测到工作区差异，请核对后重试",
            )
        )
    return result


def impact_context(db, t, r, x, p):
    item = x.data["impact"]
    plan = db.get(m.PlanVersionRow, r.approved_plan_id)
    tests = [c["id"] for c in plan.snapshot["testcases"]]
    summary = item["assessment"]
    if item["kind"] == "ADD_REPO":
        key = item["repo_key"]
        return dict(
            add_repo=dict(
                repo_key=key,
                previous_role="未确认",
                baseline_sha=repos(p).get(key, ""),
                reason=summary,
                impact_scope=key,
                plan_diff="增加仓库并全量复测",
                extra_testcases=[],
                repo_grants=[
                    dict(repo_key=k, has_write_grant=bool(e.writable(db, t, p, x, [k])))
                    for k in sorted(set(x.data["keys"]) | {key})
                ],
                range_confirmed=key in x.data["keys"],
            )
        )
    if item["kind"] == "BASELINE_CHANGED":
        old = item.get("old", x.data["baselines"])
        new = item.get("new", repos(p))
        changes = [
            dict(
                repo_key=k,
                old_baseline=old.get(k, ""),
                new_baseline=new.get(k, ""),
                affected_commits=[],
                affected_files=[],
                diff_summary=summary,
            )
            for k in sorted(old.keys() | new.keys())
            if old.get(k) != new.get(k)
        ]
        for k, sha in item.get("new_heads", {}).items():
            if x.data["heads"][k] != sha:
                changes.append(
                    dict(
                        repo_key=k,
                        old_baseline=x.data["heads"][k],
                        new_baseline=sha,
                        affected_commits=[sha],
                        affected_files=[],
                        diff_summary=summary,
                    )
                )
        return dict(
            baseline_impact=dict(
                impact_level="UNKNOWN_IMPACT",
                repo_changes=changes,
                plan_adjustment_summary=summary,
                affected_testcases=tests,
            )
        )
    return dict(
        biz_impact=dict(
            affected_modules=[
                dict(
                    module_name="、".join(x.data["keys"]),
                    stakeholders="任务本人",
                    behavior_diff=summary,
                    related_apis=[],
                )
            ],
            evidence_summary=summary,
            unknown_points=["范围外调用方待核对"],
            options=[
                dict(
                    id=key,
                    title=title,
                    description=title,
                    extra_tests=tests,
                    residual_risk="未覆盖的调用方仍需评估",
                )
                for key, title in [
                    ("ISOLATE", "限定已确认范围并继续"),
                    ("REPLAN", "停止并重新规划"),
                ]
            ],
        )
    )


def detail(db, t, selected, editable, decisions):
    if selected != t.current_revision_id:
        return {}
    if not t.active_run_id:
        kind = t.stage_label
        if kind not in (
            "SIMULATED",
            "PLANNED_NOOP",
            "CANCELLED",
            "FAILED",
            "COMPLETED",
            "ACCEPTANCE_ABANDONED",
            "PARTIAL_TERMINATED",
        ) or not db.scalar(
            select(m.Execution.run_id)
            .join(m.TaskRunRow)
            .where(m.TaskRunRow.revision_id == selected)
        ):
            return {}
        control = dict(
            run_status=kind if kind in ("CANCELLED", "FAILED") else "COMPLETED",
            pending_external_ops=False,
        )
        if kind == "SIMULATED" or t.closure_state != "OPEN":
            control["terminal_closure"] = dict(
                kind=kind,
                reason={
                    "COMPLETED": "用户验收通过",
                    "ACCEPTANCE_ABANDONED": "放弃验收",
                    "PARTIAL_TERMINATED": "部分交付终止",
                    "SIMULATED": "模拟完成，零远端写入",
                    "PLANNED_NOOP": "全仓无需改动",
                    "FAILED": "执行失败结案",
                    "CANCELLED": "取消结案",
                }[kind],
                closed_at=as_utc(t.updated_at),
                counts_as_success=kind == "COMPLETED",
            )
        return dict(execution_control=control)
    r = db.get(m.TaskRunRow, t.active_run_id)
    x = db.get(m.Execution, r.id)
    if not x and r.dispatch_mode != "TEMPORAL":
        return {}
    d = x.data if x else {}
    p = db.get(m.ProjectRow, t.project_id)
    if editable and x and x.phase == "IMPACT_PENDING":
        for decision in decisions:
            if decision.id == d["impact"]["id"]:
                decision.context = impact_context(db, t, r, x, p)
    online = bool(e.online(db, r))
    pending = r.status == "STOP_UNKNOWN" or (r.status == "CANCELLING" and not online)
    control = dict(
        run_status="STOP_VERIFICATION_PENDING" if pending else r.status, pending_external_ops=False
    )
    if not online or pending:
        node = db.get(m.Node, r.node_id)
        control["node_lost_info"] = dict(
            node_id=r.node_id,
            run_id=r.id,
            last_heartbeat=as_utc(node.heartbeat if node else r.created_at),
            reason="节点失联，原执行仍占用名额",
        )
    if r.status in ("STOP_UNKNOWN", "CANCELLING"):
        control["cancel_stages"] = [
            dict(key="fence", label="撤销写入令牌", status="DONE"),
            dict(key="stop", label="等待安全停止证据", status="IN_PROGRESS"),
            dict(key="release", label="释放活动名额", status="PENDING"),
        ]
    result = dict(execution_control=control)
    if not editable or not x:
        return result
    allowed = (
        not t.review_required
        and not e.halts(db, p)
        and p.readiness_status == "READY"
        and (p.admission or {}).get("read_allowed", True) is True
    )
    keys = d["keys"]
    writable = [k for k in keys if allowed and e.writable(db, t, p, x, [k])]
    control["pause_prechecks"] = [
        dict(key="phase", label="当前步骤允许暂停", passed=allowed and "PAUSE" in e.actions(x))
    ]
    control["resume_prechecks"] = [
        dict(key="node", label="原节点在线", passed=online),
        dict(key="grants", label="授权及策略有效", passed=len(writable) == len(keys)),
        dict(key="baseline", label="核定基线未变", passed=repos(p) == d["baselines"]),
    ]
    status = {
        "STOPPING_AGENT_FOR_HANDOVER": "WAITING_AGENT_STOP",
        "OWNER_HANDOVER": "IN_HANDOVER",
        "HANDOVER_CONFLICT": "RETURN_CONFLICT",
    }.get(x.phase, "AVAILABLE")
    ack = status in ("IN_HANDOVER", "RETURN_CONFLICT")
    requested = d.get("requested", []) if status != "AVAILABLE" else []
    can_edit = ack and online and set(requested) <= set(writable)
    hand = dict(
        status=status,
        can_write_repos=can_edit
        or (bool(writable) and online and "HANDOVER_REQUEST" in e.actions(x)),
        allowed_repos=writable,
        repo_keys=requested,
        fence_token=r.attempt_fence_token,
        missing_write_repos=sorted(set(keys) - set(writable)),
        baseline_map=d["heads"] or d["baselines"],
        stop_barriers=[
            dict(
                repo_key=k,
                stream_id=r.id + ":" + k,
                stopped=ack,
                acked_at=d.get("stopped_at") if ack else None,
            )
            for k in keys
        ]
        if requested
        else [],
        conflict_files=conflicts(d.get("conflict_files", []), requested) if ack else [],
        diff_summary="已核对人工改动仓库数 " + str(len(d["manual"])),
        last_operation_id=d.get("operation"),
    )
    if can_edit and r.dispatch_mode == "LOCAL_TICK" and not d.get("real_git"):
        paths = [lab.tree(r.id, k) for k in requested]
        hand.update(
            workspace_path=str(paths[0]) if len(paths) == 1 else str(paths[0].parent),
            branch_name="detached HEAD",
            stopped_at=d["stopped_at"],
        )
    result["handover"] = hand
    return result
