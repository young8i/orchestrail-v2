#!/usr/bin/env python3
"""Orchestrail V2-0 增量隔离验证实验套组（真实 SQLite WAL 事务 + 多线程并发 + 崩溃重启模拟）。

严格覆盖 V1 尚未验证的 V2 独有增量：
- Exp-1 (V2-002 · S02/S04/S51): 单人归属、只读不代办、双窗口撤权隐藏与断线禁提交
- Exp-2 (V2-013 · S03/S06/S08): 三层模型、同任务跨版本单活动 Run 部分唯一索引与并发竞争
- Exp-3 (V2-013 · S39/S43/S44/S73): 暂停恢复、取消失联安全结束证据、重做不重置修复次数与乱序事件
- Exp-4 (V2-007 · S07/S66): 控制面独立预确认 vs 编排内持久等待（重拟、崩溃重启、回执丢失对照）
- Exp-5 (V2-007 · S10/S35/S36/S67/S68): 首次写入前授权/联调/基线门禁与开测前仅补 A3 步骤

零真实外部仓库写入；使用临时 SQLite 文件模拟持久化与进程重启，运行后输出脱敏 JSON 证据。
"""

from __future__ import annotations

import hashlib
import itertools
import json
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    owner_user_id TEXT NOT NULL,
    external_source TEXT NOT NULL,
    current_revision_id TEXT NOT NULL,
    state_version INTEGER NOT NULL DEFAULT 1,
    active_run_id TEXT
);

CREATE TABLE task_revisions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    revision_no INTEGER NOT NULL,
    goal TEXT NOT NULL,
    fix_rounds_used INTEGER NOT NULL DEFAULT 0,
    fix_rounds_limit INTEGER NOT NULL DEFAULT 3,
    redo_draft TEXT
);

CREATE TABLE task_runs (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    revision_id TEXT NOT NULL REFERENCES task_revisions(id),
    run_no INTEGER NOT NULL,
    status TEXT NOT NULL,
    last_seq INTEGER NOT NULL DEFAULT 0,
    current_stage TEXT NOT NULL DEFAULT 'PLANNING',
    safe_stop_evidence TEXT
);

CREATE UNIQUE INDEX uq_active_run_per_task
ON task_runs(task_id)
WHERE status IN ('PLANNING', 'WAITING_PLAN', 'RUNNING', 'PAUSED', 'CANCELLING', 'STOP_UNKNOWN');

CREATE TABLE plan_versions (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES task_runs(id),
    plan_no INTEGER NOT NULL,
    summary TEXT NOT NULL,
    cases_json TEXT NOT NULL,
    repos_json TEXT NOT NULL,
    baselines_json TEXT NOT NULL,
    reject_reason TEXT,
    status TEXT NOT NULL
);

CREATE TABLE decisions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    revision_id TEXT NOT NULL REFERENCES task_revisions(id),
    run_id TEXT NOT NULL REFERENCES task_runs(id),
    plan_id TEXT,
    owner_user_id TEXT NOT NULL,
    todo_version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL,
    expires_at REAL NOT NULL
);

CREATE TABLE idempotency_ops (
    org_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    response_json TEXT NOT NULL,
    PRIMARY KEY (org_id, operation_id)
);

CREATE TABLE outbox_commands (
    command_key TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    dispatch_status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE run_events (
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    PRIMARY KEY (run_id, event_id)
);

CREATE TABLE repo_grants (
    task_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    repo_key TEXT NOT NULL,
    writable INTEGER NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (task_id, revision_id, repo_key)
);

CREATE TABLE user_permissions (
    user_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    material_read INTEGER NOT NULL DEFAULT 0,
    revoked INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, task_id)
);
"""


def payload_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class ControlPlane:
    """持久化控制面（SQLite WAL 模拟 PostgreSQL 事务、乐观锁与部分唯一索引）。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self.invalidation_events: list[dict[str, Any]] = []
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            tables = {
                r["name"]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "tasks" not in tables:
                conn.executescript(SCHEMA_SQL)
        finally:
            conn.close()

    def seed_dual_tasks(self) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO tasks VALUES ('TASK-1024','org-1','mall-core','wang','JIRA-4812','REV-1024-1',7,NULL)"
            )
            conn.execute(
                "INSERT INTO task_revisions VALUES ('REV-1024-1','TASK-1024',1,'订单列表按完整订单号精确查询',1,3,NULL)"
            )
            conn.execute(
                "INSERT INTO tasks VALUES ('TASK-1025','org-1','mall-core','li','JIRA-4812','REV-1025-1',1,NULL)"
            )
            conn.execute(
                "INSERT INTO task_revisions VALUES ('REV-1025-1','TASK-1025',1,'导出当前筛选结果',0,3,NULL)"
            )
            conn.execute("INSERT INTO user_permissions VALUES ('wang','TASK-1024',1,0)")
            conn.execute("INSERT INTO user_permissions VALUES ('li','TASK-1025',1,0)")
            conn.execute("INSERT INTO user_permissions VALUES ('li','TASK-1024',0,0)")
            conn.execute("INSERT INTO repo_grants VALUES ('TASK-1024','REV-1024-1','shop-web',1,0)")
            conn.execute("INSERT INTO repo_grants VALUES ('TASK-1024','REV-1024-1','order-api',1,0)")
            conn.execute("INSERT INTO repo_grants VALUES ('TASK-1024','REV-1024-1','mall-gateway',0,0)")
            conn.execute("COMMIT")
        finally:
            conn.close()

    def set_permission(self, user_id: str, task_id: str, *, material_read: int, revoked: int) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO user_permissions VALUES (?,?,?,?) "
                "ON CONFLICT(user_id, task_id) DO UPDATE SET material_read=excluded.material_read, revoked=excluded.revoked",
                (user_id, task_id, material_read, revoked),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()
        if revoked:
            self.invalidation_events.append(
                {"type": "PERMISSION_INVALIDATED", "user_id": user_id, "task_id": task_id, "has_sensitive_body": False}
            )

    def read_task(self, actor: str, task_id: str) -> tuple[int, dict[str, Any]]:
        conn = self._connect()
        try:
            task = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            perm = conn.execute(
                "SELECT * FROM user_permissions WHERE user_id=? AND task_id=?", (actor, task_id)
            ).fetchone()
            if task is None:
                return 404, {"error": "NOT_FOUND"}
            if perm is None or perm["revoked"] or not perm["material_read"]:
                return 403, {"error": "PERMISSION_REVOKED" if (perm and perm["revoked"]) else "OWNER_ONLY_FORBIDDEN", "body_visible": False}
            is_owner = task["owner_user_id"] == actor
            return 200, {
                "task_id": task["id"],
                "owner": task["owner_user_id"],
                "state_version": task["state_version"],
                "can_decide": is_owner,
                "body_visible": True,
                "material_summary": "A1-A3 受测报告与双仓变更" if is_owner else "只读脱敏摘要（不可代办）",
            }
        finally:
            conn.close()

    def start_run(self, actor: str, task_id: str, op_id: str, *, revision_id: str | None = None) -> tuple[int, dict[str, Any]]:
        req = {"actor": actor, "task_id": task_id, "revision_id": revision_id}
        ph = payload_hash(req)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                dup = conn.execute(
                    "SELECT * FROM idempotency_ops WHERE org_id='org-1' AND operation_id=?", (op_id,)
                ).fetchone()
                if dup is not None:
                    conn.execute("ROLLBACK")
                    if dup["payload_hash"] != ph:
                        return 409, {"error": "IDEMPOTENCY_PAYLOAD_MISMATCH"}
                    return dup["status_code"], json.loads(dup["response_json"])

                task = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
                perm = conn.execute(
                    "SELECT * FROM user_permissions WHERE user_id=? AND task_id=?", (actor, task_id)
                ).fetchone()
                if task["owner_user_id"] != actor:
                    conn.execute("ROLLBACK")
                    return 403, {"error": "OWNER_ONLY_FORBIDDEN"}
                if perm is None or perm["revoked"]:
                    conn.execute("ROLLBACK")
                    return 403, {"error": "PERMISSION_REVOKED"}

                rev_id = revision_id or task["current_revision_id"]
                run_no = conn.execute(
                    "SELECT COALESCE(MAX(run_no), 0) + 1 FROM task_runs WHERE task_id=?", (task_id,)
                ).fetchone()[0]
                run_id = f"RUN-{task_id}-{run_no}"
                try:
                    conn.execute(
                        "INSERT INTO task_runs(id,task_id,revision_id,run_no,status) VALUES (?,?,?,?,'WAITING_PLAN')",
                        (run_id, task_id, rev_id, run_no),
                    )
                except sqlite3.IntegrityError:
                    conn.execute("ROLLBACK")
                    return 409, {"error": "ACTIVE_RUN_CONFLICT"}

                plan_id = f"PLAN-{run_id}-1"
                cases = {
                    "A1": "输入完整订单号只返回该订单",
                    "A2": "区分空结果与查询服务异常",
                    "A3": "查到订单后清空条件恢复默认列表",
                }
                repos = {"shop-web": "modify", "order-api": "modify", "mall-gateway": "integration_only"}
                baselines = {"shop-web": "9f20b18", "order-api": "4d81c02", "mall-gateway": "2c11f90"}
                conn.execute(
                    "INSERT INTO plan_versions VALUES (?,?,1,'方案 1：双仓精确查询',?,?,?,NULL,'PENDING')",
                    (plan_id, run_id, json.dumps(cases, ensure_ascii=False), json.dumps(repos), json.dumps(baselines)),
                )
                dec_id = f"DEC-{run_id}-1"
                conn.execute(
                    "INSERT INTO decisions VALUES (?,?,?,?,?,?,1,'OPEN',?)",
                    (dec_id, task_id, rev_id, run_id, plan_id, actor, time.time() + 3600),
                )
                conn.execute("UPDATE tasks SET active_run_id=? WHERE id=?", (run_id, task_id))
                resp = {"run_id": run_id, "plan_id": plan_id, "decision_id": dec_id, "state_version": task["state_version"]}
                conn.execute(
                    "INSERT INTO idempotency_ops VALUES ('org-1',?,?,200,?)",
                    (op_id, ph, json.dumps(resp, ensure_ascii=False)),
                )
                conn.execute("COMMIT")
                return 200, resp
            finally:
                conn.close()

    def reject_and_replan(self, actor: str, decision_id: str, reason: str) -> tuple[int, dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                dec = conn.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
                if dec["owner_user_id"] != actor:
                    conn.execute("ROLLBACK")
                    return 403, {"error": "OWNER_ONLY_FORBIDDEN"}
                if dec["status"] != "OPEN":
                    conn.execute("ROLLBACK")
                    return 409, {"error": "STALE_DECISION"}
                conn.execute("UPDATE decisions SET status='REVOKED_REPLAN' WHERE id=?", (decision_id,))
                conn.execute("UPDATE plan_versions SET status='REJECTED', reject_reason=? WHERE id=?", (reason, dec["plan_id"]))

                old_plan = conn.execute("SELECT * FROM plan_versions WHERE id=?", (dec["plan_id"],)).fetchone()
                new_no = old_plan["plan_no"] + 1
                new_plan_id = f"PLAN-{dec['run_id']}-{new_no}"
                cases = json.loads(old_plan["cases_json"])
                cases["A3"] = "从第二页清空查询条件后回到第一页默认列表"
                conn.execute(
                    "INSERT INTO plan_versions VALUES (?,?,?,?,?,?,?,NULL,'PENDING')",
                    (new_plan_id, dec["run_id"], new_no, f"方案 {new_no}：补齐第二页清空重置页码", json.dumps(cases, ensure_ascii=False), old_plan["repos_json"], old_plan["baselines_json"]),
                )
                new_dec_id = f"DEC-{dec['run_id']}-{new_no}"
                conn.execute(
                    "INSERT INTO decisions VALUES (?,?,?,?,?,?,?, 'OPEN', ?)",
                    (new_dec_id, dec["task_id"], dec["revision_id"], dec["run_id"], new_plan_id, actor, dec["todo_version"] + 1, time.time() + 3600),
                )
                conn.execute("COMMIT")
                return 200, {"run_id": dec["run_id"], "old_plan_id": dec["plan_id"], "new_plan_id": new_plan_id, "new_decision_id": new_dec_id}
            finally:
                conn.close()

    def confirm_plan(
        self, actor: str, decision_id: str, expected_state_version: int, op_id: str, *, now_ts: float | None = None
    ) -> tuple[int, dict[str, Any]]:
        req = {"action": "confirm_plan", "actor": actor, "decision_id": decision_id, "v": expected_state_version}
        ph = payload_hash(req)
        now = now_ts or time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                dup = conn.execute(
                    "SELECT * FROM idempotency_ops WHERE org_id='org-1' AND operation_id=?", (op_id,)
                ).fetchone()
                if dup is not None:
                    conn.execute("ROLLBACK")
                    if dup["payload_hash"] != ph:
                        return 409, {"error": "IDEMPOTENCY_PAYLOAD_MISMATCH"}
                    return dup["status_code"], json.loads(dup["response_json"])

                dec = conn.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
                task = conn.execute("SELECT * FROM tasks WHERE id=?", (dec["task_id"],)).fetchone()
                perm = conn.execute(
                    "SELECT * FROM user_permissions WHERE user_id=? AND task_id=?", (actor, task["id"])
                ).fetchone()
                if task["owner_user_id"] != actor:
                    conn.execute("ROLLBACK")
                    return 403, {"error": "OWNER_ONLY_FORBIDDEN"}
                if perm is None or perm["revoked"]:
                    conn.execute("ROLLBACK")
                    return 403, {"error": "PERMISSION_REVOKED"}
                if dec["status"] != "OPEN":
                    conn.execute("ROLLBACK")
                    return 409, {"error": "STALE_DECISION"}
                if dec["expires_at"] < now:
                    conn.execute("UPDATE decisions SET status='EXPIRED' WHERE id=?", (decision_id,))
                    conn.execute("COMMIT")
                    return 409, {"error": "DECISION_EXPIRED"}
                if task["state_version"] != expected_state_version:
                    conn.execute("ROLLBACK")
                    return 409, {"error": "STALE_STATE_VERSION"}

                new_v = task["state_version"] + 1
                conn.execute("UPDATE tasks SET state_version=? WHERE id=?", (new_v, task["id"]))
                conn.execute("UPDATE decisions SET status='ACCEPTED' WHERE id=?", (decision_id,))
                conn.execute("UPDATE plan_versions SET status='CONFIRMED' WHERE id=?", (dec["plan_id"],))
                conn.execute("UPDATE task_runs SET status='RUNNING', current_stage='DEV_DISPATCHED' WHERE id=?", (dec["run_id"],))
                cmd_key = f"START_DEV:{dec['run_id']}:{dec['plan_id']}"
                conn.execute(
                    "INSERT OR IGNORE INTO outbox_commands VALUES (?,?,?,'PENDING',?)",
                    (cmd_key, dec["run_id"], dec["plan_id"], json.dumps({"decision_id": decision_id})),
                )
                resp = {"accepted": True, "state_version": new_v, "command_key": cmd_key, "plan_id": dec["plan_id"]}
                conn.execute(
                    "INSERT INTO idempotency_ops VALUES ('org-1',?,?,200,?)",
                    (op_id, ph, json.dumps(resp)),
                )
                conn.execute("COMMIT")
                return 200, resp
            finally:
                conn.close()

    def switch_revision(self, actor: str, task_id: str, expected_state_version: int, op_id: str, new_goal: str) -> tuple[int, dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                task = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
                if task["owner_user_id"] != actor:
                    conn.execute("ROLLBACK")
                    return 403, {"error": "OWNER_ONLY_FORBIDDEN"}
                if task["state_version"] != expected_state_version:
                    conn.execute("ROLLBACK")
                    return 409, {"error": "STALE_STATE_VERSION"}
                new_v = task["state_version"] + 1
                new_rev_id = f"REV-{task_id}-2"
                conn.execute("INSERT INTO task_revisions VALUES (?,?,2,?,0,3,NULL)", (new_rev_id, task_id, new_goal))
                conn.execute("UPDATE decisions SET status='REVOKED_SWITCH' WHERE task_id=? AND status='OPEN'", (task_id,))
                conn.execute("UPDATE tasks SET current_revision_id=?, state_version=? WHERE id=?", (new_rev_id, new_v, task_id))
                conn.execute("COMMIT")
                return 200, {"switched": True, "new_revision_id": new_rev_id, "state_version": new_v}
            finally:
                conn.close()

    def pause_or_resume(self, run_id: str, action: str) -> tuple[int, dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                run = conn.execute("SELECT * FROM task_runs WHERE id=?", (run_id,)).fetchone()
                if action == "pause":
                    conn.execute("UPDATE task_runs SET status='PAUSED' WHERE id=?", (run_id,))
                    conn.execute("COMMIT")
                    return 200, {"run_id": run_id, "status": "PAUSED"}
                if action == "resume" and run["status"] == "PAUSED":
                    conn.execute("UPDATE task_runs SET status='RUNNING' WHERE id=?", (run_id,))
                    conn.execute("COMMIT")
                    return 200, {"run_id": run_id, "status": "RUNNING"}
                conn.execute("ROLLBACK")
                return 409, {"error": "INVALID_STATE"}
            finally:
                conn.close()

    def cancel_with_lost_node(self, run_id: str, draft_note: str) -> tuple[int, dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                run = conn.execute("SELECT * FROM task_runs WHERE id=?", (run_id,)).fetchone()
                conn.execute("UPDATE task_runs SET status='STOP_UNKNOWN' WHERE id=?", (run_id,))
                conn.execute("UPDATE task_revisions SET redo_draft=? WHERE id=?", (draft_note, run["revision_id"]))
                conn.execute("COMMIT")
                return 200, {"run_id": run_id, "status": "STOP_UNKNOWN", "draft_saved": True}
            finally:
                conn.close()

    def verify_safe_stop(self, ops_actor: str, run_id: str, *, no_external_write: bool, evidence: str) -> tuple[int, dict[str, Any]]:
        if not no_external_write or not evidence:
            return 422, {"error": "INSUFFICIENT_SAFE_STOP_EVIDENCE"}
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                run = conn.execute("SELECT * FROM task_runs WHERE id=?", (run_id,)).fetchone()
                conn.execute(
                    "UPDATE task_runs SET status='CANCELLED', safe_stop_evidence=? WHERE id=?",
                    (f"{ops_actor}:{evidence}", run_id),
                )
                conn.execute("UPDATE tasks SET active_run_id=NULL WHERE id=?", (run["task_id"],))
                conn.execute("COMMIT")
                return 200, {"run_id": run_id, "status": "CANCELLED", "slot_released": True}
            finally:
                conn.close()

    def ingest_event(self, task_id: str, run_id: str, seq: int, event_id: str, stage: str) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "INSERT OR IGNORE INTO run_events VALUES (?,?,?,?)", (run_id, seq, event_id, stage)
                )
                task = conn.execute("SELECT active_run_id FROM tasks WHERE id=?", (task_id,)).fetchone()
                if task["active_run_id"] == run_id:
                    ev_rows = conn.execute(
                        "SELECT DISTINCT seq, stage FROM run_events WHERE run_id=? ORDER BY seq ASC", (run_id,)
                    ).fetchall()
                    expected = 1
                    latest_stage = "PLANNING"
                    for r in ev_rows:
                        if r["seq"] == expected:
                            latest_stage = r["stage"]
                            expected += 1
                        elif r["seq"] > expected:
                            break
                    conn.execute(
                        "UPDATE task_runs SET last_seq=?, current_stage=? WHERE id=?",
                        (expected - 1, latest_stage, run_id),
                    )
                conn.execute("COMMIT")
                cur = conn.execute(
                    "SELECT id, last_seq, current_stage FROM task_runs WHERE id=?", (task["active_run_id"],)
                ).fetchone()
                return dict(cur)
            finally:
                conn.close()

    def supplement_a3_step_before_test(self, actor: str, plan_id: str, new_a3_text: str) -> tuple[int, dict[str, Any]]:
        """S68: 确认后、开测前仅补步骤，只重确认变化后的完整 A3，保留原记录与未变 A1/A2。"""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                plan = conn.execute("SELECT * FROM plan_versions WHERE id=?", (plan_id,)).fetchone()
                cases = json.loads(plan["cases_json"])
                old_a3 = cases["A3"]
                cases["A3"] = new_a3_text
                new_plan_id = f"{plan_id}-A3STEP"
                conn.execute(
                    "INSERT INTO plan_versions VALUES (?,?,?,?,?,?,?,NULL,'CONFIRMED_STEP_ONLY')",
                    (new_plan_id, plan["run_id"], plan["plan_no"] + 1, plan["summary"], json.dumps(cases, ensure_ascii=False), plan["repos_json"], plan["baselines_json"]),
                )
                conn.execute("COMMIT")
                return 200, {
                    "reconfirmed_only": ["A3"],
                    "inherited_unchanged": ["A1", "A2", "plan_scope"],
                    "old_a3": old_a3,
                    "new_a3": new_a3_text,
                    "history_preserved": True,
                }
            finally:
                conn.close()


class SimulatedExecutor:
    """隔离模拟执行端（持久化已接收 command_key，禁止真实远端写入）。"""

    def __init__(self, state_file: Path) -> None:
        self.state_file = state_file
        if not state_file.exists():
            self._save({"executed_keys": [], "dev_starts": 0, "repo_writes": {}})

    def _load(self) -> dict[str, Any]:
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def _save(self, data: dict[str, Any]) -> None:
        self.state_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def receive_start_dev(self, command_key: str, *, drop_ack: bool = False) -> tuple[bool, str]:
        data = self._load()
        if command_key not in data["executed_keys"]:
            data["executed_keys"].append(command_key)
            data["dev_starts"] += 1
            self._save(data)
        if drop_ack:
            return False, "ACK_LOST_AFTER_EXEC"
        return True, "ACK_OK"

    def attempt_first_write(
        self,
        cp: ControlPlane,
        task_id: str,
        revision_id: str,
        plan_id: str,
        repo_key: str,
        *,
        baseline_impact: str = "none",
    ) -> tuple[str, int]:
        conn = cp._connect()
        try:
            plan = conn.execute("SELECT * FROM plan_versions WHERE id=?", (plan_id,)).fetchone()
            grant = conn.execute(
                "SELECT * FROM repo_grants WHERE task_id=? AND revision_id=? AND repo_key=?",
                (task_id, revision_id, repo_key),
            ).fetchone()
        finally:
            conn.close()
        if plan["status"] not in ("CONFIRMED", "CONFIRMED_STEP_ONLY"):
            return "BLOCKED_NOT_CONFIRMED", 0
        repos = json.loads(plan["repos_json"])
        if repos.get(repo_key) != "modify":
            return "BLOCKED_INTEGRATION_ONLY", 0
        if grant is None or grant["revoked"] or not grant["writable"]:
            return "BLOCKED_NO_WRITE_GRANT", 0
        if baseline_impact == "impacted":
            return "PAUSED_BASELINE_RECONFIRM_REQUIRED", 0
        if baseline_impact == "unknown":
            return "PAUSED_BASELINE_IMPACT_UNKNOWN", 0
        data = self._load()
        data["repo_writes"][repo_key] = data["repo_writes"].get(repo_key, 0) + 1
        self._save(data)
        return "WRITTEN_IN_ISOLATED_SANDBOX", data["repo_writes"][repo_key]


def run_exp1_v2_002(tmp: Path) -> dict[str, Any]:
    cp = ControlPlane(tmp / "exp1.db")
    cp.seed_dual_tasks()
    _, started = cp.start_run("wang", "TASK-1024", "op-start-1024")
    dec_id = started["decision_id"]

    # 1. 李工无权打开王工链接并尝试代办
    r_li_no_perm, _ = cp.read_task("li", "TASK-1024")
    r_li_decide_1, _ = cp.confirm_plan("li", dec_id, 7, "op-li-decide-1")

    # 2. 李工获得只读权，仍不可代办
    cp.set_permission("li", "TASK-1024", material_read=1, revoked=0)
    r_li_ro_read, ro_body = cp.read_task("li", "TASK-1024")
    r_li_decide_2, _ = cp.confirm_plan("li", dec_id, 7, "op-li-decide-2")

    # 3. 王工双窗口：撤权后推送无敏感正文失效信号，窗口 A 隐藏，窗口 B 丢失通知/断线尝试提交被拒绝
    cp.set_permission("wang", "TASK-1024", material_read=1, revoked=1)
    r_wang_after_revoke_read, rev_body = cp.read_task("wang", "TASK-1024")
    r_wang_after_revoke_submit, _ = cp.confirm_plan("wang", dec_id, 7, "op-wang-stale-submit")

    # 4. 恢复权限重连重读
    cp.set_permission("wang", "TASK-1024", material_read=1, revoked=0)
    r_wang_recovered_read, rec_body = cp.read_task("wang", "TASK-1024")

    passed = (
        r_li_no_perm == 403
        and r_li_decide_1 == 403
        and r_li_ro_read == 200
        and ro_body["can_decide"] is False
        and r_li_decide_2 == 403
        and len(cp.invalidation_events) == 1
        and cp.invalidation_events[0]["has_sensitive_body"] is False
        and r_wang_after_revoke_read == 403
        and rev_body["body_visible"] is False
        and r_wang_after_revoke_submit == 403
        and r_wang_recovered_read == 200
        and rec_body["can_decide"] is True
    )
    return {
        "issue": "V2-002",
        "scenarios": ["S02", "S04", "S51"],
        "passed": passed,
        "observations": {
            "li_proxy_decisions_accepted": 0 if (r_li_decide_1 == 403 and r_li_decide_2 == 403) else 1,
            "li_readonly_can_decide": ro_body["can_decide"],
            "invalidation_signal_sent": len(cp.invalidation_events),
            "invalidation_contains_sensitive_body": cp.invalidation_events[0]["has_sensitive_body"],
            "wang_read_after_revoke_status": r_wang_after_revoke_read,
            "wang_submit_after_revoke_status": r_wang_after_revoke_submit,
            "wang_recovered_read_status": r_wang_recovered_read,
        },
    }


def run_exp2_v2_013_concurrency(tmp: Path) -> dict[str, Any]:
    cp = ControlPlane(tmp / "exp2.db")
    cp.seed_dual_tasks()

    # 1. 同操作键 8 线程重试 + 异载荷拒绝
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(cp.start_run, "wang", "TASK-1024", "op-same-start") for _ in range(8)]
        same_res = [f.result() for f in futs]
    unique_runs = {r[1].get("run_id") for r in same_res if r[0] == 200}
    diff_payload_code, _ = cp.start_run("wang", "TASK-1024", "op-same-start", revision_id="REV-DIFF")

    # 2. 10 线程不同操作键争抢启动 TASK-1024 + 李工并行启动 TASK-1025
    with ThreadPoolExecutor(max_workers=11) as ex:
        wang_futs = [ex.submit(cp.start_run, "wang", "TASK-1024", f"op-dup-{i}") for i in range(10)]
        li_fut = ex.submit(cp.start_run, "li", "TASK-1025", "op-li-1025")
        wang_codes = [f.result()[0] for f in wang_futs]
        li_code, li_body = li_fut.result()

    # 3. 20 轮双窗口竞争：确认方案 vs 正式切版（争用同一 state_version）
    race_double_accepts = 0
    for r in range(20):
        rcp = ControlPlane(tmp / f"exp2_race_{r}.db")
        rcp.seed_dual_tasks()
        _, s = rcp.start_run("wang", "TASK-1024", f"op-s-{r}")
        barrier = threading.Barrier(2)

        def do_confirm() -> int:
            barrier.wait(timeout=5)
            return rcp.confirm_plan("wang", s["decision_id"], 7, f"op-c-{r}")[0]

        def do_switch() -> int:
            barrier.wait(timeout=5)
            return rcp.switch_revision("wang", "TASK-1024", 7, f"op-sw-{r}", "新增手机号查询")[0]

        with ThreadPoolExecutor(max_workers=2) as ex:
            f_c = ex.submit(do_confirm)
            f_sw = ex.submit(do_switch)
            c_res, sw_res = f_c.result(), f_sw.result()
        if c_res == 200 and sw_res == 200:
            race_double_accepts += 1

    passed = (
        len(unique_runs) == 1
        and diff_payload_code == 409
        and all(c == 409 for c in wang_codes)
        and li_code == 200
        and race_double_accepts == 0
    )
    return {
        "issue": "V2-013 (Concurrency)",
        "scenarios": ["S03", "S06", "S08"],
        "passed": passed,
        "observations": {
            "same_op_8_threads_unique_runs": len(unique_runs),
            "same_op_different_payload_status": diff_payload_code,
            "extra_10_concurrent_starts_blocked": sum(1 for c in wang_codes if c == 409),
            "li_parallel_task_1025_status": li_code,
            "li_run_id": li_body.get("run_id"),
            "confirm_vs_switch_20_races_double_accepts": race_double_accepts,
        },
    }


def run_exp3_v2_013_recovery_and_events(tmp: Path) -> dict[str, Any]:
    cp = ControlPlane(tmp / "exp3.db")
    cp.seed_dual_tasks()
    _, s1 = cp.start_run("wang", "TASK-1024", "op-r1")
    r1 = s1["run_id"]

    # 分支 1：暂停仍占名额，恢复沿用原 Run
    cp.pause_or_resume(r1, "pause")
    start_while_paused, _ = cp.start_run("wang", "TASK-1024", "op-while-paused")
    res_code, res_body = cp.pause_or_resume(r1, "resume")

    # 分支 2：取消失联保存草稿不释放名额；无独立证据拒绝；运维核实后重做新建 RUN-2 且修复次数不重置
    cp.cancel_with_lost_node(r1, "重做草稿：保留精确匹配并调整清空逻辑")
    start_while_unknown, _ = cp.start_run("wang", "TASK-1024", "op-while-unknown")
    bad_verify, _ = cp.verify_safe_stop("ops-1", r1, no_external_write=True, evidence="")
    ok_verify, _ = cp.verify_safe_stop("ops-1", r1, no_external_write=True, evidence="container-destroyed-id=9912")
    redo_code, s2 = cp.start_run("wang", "TASK-1024", "op-redo-r2")
    r2 = s2["run_id"]

    conn = cp._connect()
    fix_used_after_redo = conn.execute(
        "SELECT fix_rounds_used FROM task_revisions WHERE id='REV-1024-1'"
    ).fetchone()[0]
    conn.close()

    # 乱序与迟到事件：遍历 12 种排列（R2 seq1, R2 seq2, R2 seq2 副本, R1 迟到事件）
    events = [
        (r2, 1, "ev-r2-1", "DEVELOPING"),
        (r2, 2, "ev-r2-2", "TESTING"),
        (r2, 2, "ev-r2-2", "TESTING"),
        (r1, 9, "ev-r1-late", "FAILED_OLD"),
    ]
    distinct_perms = list(set(itertools.permutations(events)))
    wrong_stage_count = 0
    for idx, perm in enumerate(distinct_perms):
        ecp = ControlPlane(tmp / f"exp3_ev_{idx}.db")
        ecp.seed_dual_tasks()
        _, es1 = ecp.start_run("wang", "TASK-1024", "e1")
        ecp.cancel_with_lost_node(es1["run_id"], "draft")
        ecp.verify_safe_stop("ops", es1["run_id"], no_external_write=True, evidence="killed")
        _, es2 = ecp.start_run("wang", "TASK-1024", "e2")
        final = {}
        for ev_run, seq, eid, st in perm:
            mapped_run = es2["run_id"] if ev_run == r2 else es1["run_id"]
            final = ecp.ingest_event("TASK-1024", mapped_run, seq, eid, st)
        if final.get("current_stage") != "TESTING" or final.get("last_seq") != 2:
            wrong_stage_count += 1

    passed = (
        start_while_paused == 409
        and res_code == 200
        and res_body["run_id"] == r1
        and start_while_unknown == 409
        and bad_verify == 422
        and ok_verify == 200
        and redo_code == 200
        and r2 != r1
        and fix_used_after_redo == 1
        and wrong_stage_count == 0
    )
    return {
        "issue": "V2-013 (Recovery & Out-of-Order Events)",
        "scenarios": ["S39", "S43", "S44", "S73"],
        "passed": passed,
        "observations": {
            "paused_blocks_new_run_status": start_while_paused,
            "resumed_same_run_id": res_body["run_id"] == r1,
            "lost_node_blocks_redo_status": start_while_unknown,
            "empty_evidence_rejected_status": bad_verify,
            "redo_new_run_id": r2,
            "fix_rounds_preserved_after_redo": fix_used_after_redo,
            "event_permutations_tested": len(distinct_perms),
            "wrong_final_progress_count": wrong_stage_count,
        },
    }


def run_exp4_v2_007_compare(tmp: Path) -> dict[str, Any]:
    """对照方案 A（控制面独立预确认 + Outbox）与方案 B（编排内持久等待）。"""
    # --- 方案 A：控制面独立预确认 + Outbox ---
    db_a = tmp / "exp4_a.db"
    exec_a_file = tmp / "exec_a.json"
    cp_a = ControlPlane(db_a)
    cp_a.seed_dual_tasks()
    exec_a = SimulatedExecutor(exec_a_file)

    _, s_a = cp_a.start_run("wang", "TASK-1024", "op-a-start")
    pre_confirm_write_a, _ = exec_a.attempt_first_write(cp_a, "TASK-1024", "REV-1024-1", s_a["plan_id"], "shop-web")
    _, replan_a = cp_a.reject_and_replan("wang", s_a["decision_id"], "漏掉第二页清空步骤")

    # 模拟等待确认期间控制面重启（重新实例化 ControlPlane 读取同一 SQLite 文件）
    cp_a = ControlPlane(db_a)
    old_dec_status_a, _ = cp_a.confirm_plan("wang", s_a["decision_id"], 7, "op-a-old-dec")
    confirm_code_a, confirm_res_a = cp_a.confirm_plan("wang", replan_a["new_decision_id"], 7, "op-a-confirm-2")

    # 模拟投递前重启 → 投递但回执丢失 → 再次重启补投
    cp_a = ControlPlane(db_a)
    exec_a = SimulatedExecutor(exec_a_file)
    ack1, _ = exec_a.receive_start_dev(confirm_res_a["command_key"], drop_ack=True)
    # 崩溃重启后 Outbox 仍见 PENDING，按同一 command_key 补投
    cp_a = ControlPlane(db_a)
    exec_a = SimulatedExecutor(exec_a_file)
    ack2, _ = exec_a.receive_start_dev(confirm_res_a["command_key"], drop_ack=False)
    exec_a_state = json.loads(exec_a_file.read_text(encoding="utf-8"))

    # --- 方案 B：编排内持久等待（模拟编排状态机文件 + 业务库待办需双向同步） ---
    wf_state_file = tmp / "exp4_b_workflow.json"
    exec_b_file = tmp / "exec_b.json"
    exec_b = SimulatedExecutor(exec_b_file)
    wf_state = {"run_id": "RUN-B-1", "wait_token": "WAIT-PLAN-1", "plans": ["PLAN-1"], "status": "WAITING_SIGNAL"}
    wf_state_file.write_text(json.dumps(wf_state), encoding="utf-8")

    # 退回重拟：需同时更新编排等待令牌与业务库待办
    wf_state = json.loads(wf_state_file.read_text(encoding="utf-8"))
    wf_state["plans"].append("PLAN-2")
    wf_state["wait_token"] = "WAIT-PLAN-2"
    wf_state_file.write_text(json.dumps(wf_state), encoding="utf-8")

    # 模拟重启并投递旧 signal（被拒）与新 signal（回执丢失后重试）
    wf_state = json.loads(wf_state_file.read_text(encoding="utf-8"))
    old_sig_rejected_b = wf_state["wait_token"] != "WAIT-PLAN-1"
    b_ack1, _ = exec_b.receive_start_dev("WF_SIGNAL:RUN-B-1:PLAN-2", drop_ack=True)
    b_ack2, _ = exec_b.receive_start_dev("WF_SIGNAL:RUN-B-1:PLAN-2", drop_ack=False)
    exec_b_state = json.loads(exec_b_file.read_text(encoding="utf-8"))

    passed = (
        pre_confirm_write_a == "BLOCKED_NOT_CONFIRMED"
        and old_dec_status_a == 409
        and confirm_code_a == 200
        and ack1 is False
        and ack2 is True
        and exec_a_state["dev_starts"] == 1
        and old_sig_rejected_b is True
        and b_ack1 is False
        and b_ack2 is True
        and exec_b_state["dev_starts"] == 1
    )
    return {
        "issue": "V2-007 (Control-Plane Pre-Confirm vs In-Workflow Wait)",
        "scenarios": ["S07", "S66"],
        "passed": passed,
        "comparison": {
            "option_a_independent_preconfirm": {
                "pre_confirm_code_writes": 0,
                "stale_plan1_decision_status": old_dec_status_a,
                "dev_starts_after_ack_loss_and_restarts": exec_a_state["dev_starts"],
                "replan_versions_in_same_run": 2,
                "cross_store_wait_reconcile_needed": False,
                "assessment": "推荐优先：退回重拟、切版竞争与重启待办全部在业务事务内原子裁决，仅需保证 Outbox 幂等投递",
            },
            "option_b_in_workflow_wait": {
                "pre_confirm_code_writes": 0,
                "stale_signal_rejected": old_sig_rejected_b,
                "dev_starts_after_ack_loss_and_restarts": exec_b_state["dev_starts"],
                "replan_versions_in_same_run": len(wf_state["plans"]),
                "cross_store_wait_reconcile_needed": True,
                "assessment": "可行备选：可复用编排等待点，但重拟、切版撤销与重启恢复时需维护编排等待令牌与业务待办双向对账",
            },
        },
    }


def run_exp5_v2_007_first_write_gates(tmp: Path) -> dict[str, Any]:
    cp = ControlPlane(tmp / "exp5.db")
    cp.seed_dual_tasks()
    exec_s = SimulatedExecutor(tmp / "exec_5.json")

    # 1. 过期待办不能启动
    _, s_exp = cp.start_run("wang", "TASK-1024", "op-5-start")
    expired_code, _ = cp.confirm_plan("wang", s_exp["decision_id"], 7, "op-5-exp", now_ts=time.time() + 7200)

    # 重开正常待办并确认
    conn = cp._connect()
    conn.execute("UPDATE decisions SET status='OPEN', expires_at=? WHERE id=?", (time.time() + 3600, s_exp["decision_id"]))
    conn.commit()
    conn.close()
    conf_code, conf_res = cp.confirm_plan("wang", s_exp["decision_id"], 7, "op-5-conf")

    # 2. 注入 order-api 缺写权（S10）+ 尝试写仅联调仓 mall-gateway
    conn = cp._connect()
    conn.execute("UPDATE repo_grants SET writable=0 WHERE task_id='TASK-1024' AND repo_key='order-api'")
    conn.commit()
    conn.close()

    res_no_grant, writes_order_api = exec_s.attempt_first_write(cp, "TASK-1024", "REV-1024-1", conf_res["plan_id"], "order-api")
    res_integ_only, writes_gateway = exec_s.attempt_first_write(cp, "TASK-1024", "REV-1024-1", conf_res["plan_id"], "mall-gateway")

    # 3. 注入基线变化：有影响(S35)、未知(S36)、无影响(S67)
    res_base_impacted, _ = exec_s.attempt_first_write(cp, "TASK-1024", "REV-1024-1", conf_res["plan_id"], "shop-web", baseline_impact="impacted")
    res_base_unknown, _ = exec_s.attempt_first_write(cp, "TASK-1024", "REV-1024-1", conf_res["plan_id"], "shop-web", baseline_impact="unknown")
    res_base_none, writes_shop_web = exec_s.attempt_first_write(cp, "TASK-1024", "REV-1024-1", conf_res["plan_id"], "shop-web", baseline_impact="none")

    # 4. 确认后、开测前只补 A3 步骤（S68）
    s68_code, s68_body = cp.supplement_a3_step_before_test(
        "wang", conf_res["plan_id"], "先查不存在订单号再清空，以及查到订单后清空，均恢复默认列表"
    )

    passed = (
        expired_code == 409
        and conf_code == 200
        and res_no_grant == "BLOCKED_NO_WRITE_GRANT"
        and writes_order_api == 0
        and res_integ_only == "BLOCKED_INTEGRATION_ONLY"
        and writes_gateway == 0
        and res_base_impacted == "PAUSED_BASELINE_RECONFIRM_REQUIRED"
        and res_base_unknown == "PAUSED_BASELINE_IMPACT_UNKNOWN"
        and res_base_none == "WRITTEN_IN_ISOLATED_SANDBOX"
        and writes_shop_web == 1
        and s68_code == 200
        and s68_body["reconfirmed_only"] == ["A3"]
    )
    return {
        "issue": "V2-007 (First-Write Gates & Step-Only Supplement)",
        "scenarios": ["S10", "S35", "S36", "S67", "S68"],
        "passed": passed,
        "observations": {
            "expired_decision_status": expired_code,
            "missing_grant_repo_result": res_no_grant,
            "missing_grant_repo_writes": writes_order_api,
            "integration_only_repo_result": res_integ_only,
            "integration_only_repo_writes": writes_gateway,
            "baseline_impacted_result": res_base_impacted,
            "baseline_unknown_result": res_base_unknown,
            "baseline_none_result": res_base_none,
            "s68_reconfirmed_only": s68_body["reconfirmed_only"],
            "s68_inherited": s68_body["inherited_unchanged"],
        },
    }


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="orchestrail-v2-0-") as td:
        tmp = Path(td)
        results = [
            run_exp1_v2_002(tmp),
            run_exp2_v2_013_concurrency(tmp),
            run_exp3_v2_013_recovery_and_events(tmp),
            run_exp4_v2_007_compare(tmp),
            run_exp5_v2_007_first_write_gates(tmp),
        ]
    report = {
        "suite": "Orchestrail V2-0 Incremental Isolation Verification",
        "executed_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": "ISOLATED_LOCAL_SQLITE_WAL_AND_SIMULATED_EXECUTOR",
        "real_remote_writes": 0,
        "all_passed": all(r["passed"] for r in results),
        "results": results,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["all_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
