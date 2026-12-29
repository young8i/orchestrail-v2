from . import schemas as s
from .errors import CODES


def configure_schema(app, sandbox):
    schema = app.openapi()
    schema["x-ai-executor"] = {
        "cost": "Amounts are decimal USD strings. Usage is per run, budget is cumulative per task. cached_tokens may be null.",
        "optional": "Legacy records may omit AI metadata. Plan and Review include cost_estimated. validation_errors contains at most five safe strings.",
        "events": "Only ai_execution_updated is emitted. Ignore ai- IDs for Last-Event-ID. Refresh authenticated execution.",
        "errors": "Async provider errors appear in execution.last_ai_error. RETRY can return 428 trigger_stage=RUNTIME or 422 hard budget.",
        "phases": ["AI_RETRYABLE_BLOCKED", "AI_SOFT_BUDGET_PAUSED", "AI_BUDGET_HARD_LIMIT_BLOCKED"],
    }
    if app.state.execution:
        schema["x-wave3a"] = {
            "client": "812d4f8",
            "enable": "ORCHESTRAIL_LOCAL_PILOT=true + sandbox + execution + temporary lab and database",
            "cursor": "Only timeline_event advances the numeric Last-Event-ID. del-* and lease-* are replayable notifications.",
            "refresh": "{delivery_id,repositories,operation_id}",
            "approval": "Use resolve.state_version for execute, never the preflight version. Retain server IDs for resume_missing_only.",
            "resume": "task.delivery_decision_id, task.delivery_preflight_id, task.delivery_binding_hash. PUSHED needs MR only.",
            "local_mr": "Same-origin read-only /v2/_sandbox/mrs/{delivery_id}/{repo_key} requires an authorized session.",
        }
        schema["x-wave2"] = {
            "enable": "ORCHESTRAIL_EXECUTION=true",
            "client": "bf28437",
            "preflight": "{} 只读取有效绑定。提供 expected_state_version 可在过期后重新建待办。交付使用服务端 decision_id，禁止构造 DEC-SIM-*。",
            "grant": "确认方案不授予写权。另行 POST /v2/tasks/{task_id}/repo-write-grants，传 expected_state_version、repo_keys、reason。",
            "client_changes": [
                "补上逐仓授权与缺权重试入口",
                "无需改动结案按 NOOP_CLOSE_CONFIRM 待办显示，不依赖已交付仓库行",
                "终态停用执行控制按钮，失联核实时使用 lost_runs 的真实 run_id",
                "审计只返回元数据，不回显自由文本和内部记录",
            ],
            "actions": {
                "ADD_REPO_CONFIRM": ["CONFIRM", "REJECT"],
                "BASELINE_IMPACT_CONFIRM": ["CONFIRM_ADJUSTMENT", "REPLAN"],
                "BIZ_IMPACT_CONFIRM": ["SELECT_OPTION", "PAUSE_TASK"],
                "DELIVERY_CONFIRM_REAL": [
                    "CONFIRM_REAL_DELIVERY",
                    "RETURN_TO_FIX",
                    "CANCEL_DELIVERY",
                ],
                "ACCEPTANCE_DECIDE": ["ACCEPT_PASS", "REJECT_RETURN", "ABANDON_ACCEPTANCE"],
                "DELIVERY_CONFIRM_SIMULATION": [
                    "CONFIRM_SIMULATION",
                    "RETURN_TO_FIX",
                    "CANCEL_DELIVERY",
                ],
                "NOOP_CLOSE_CONFIRM": ["CONFIRM_NOOP_CLOSE", "RETURN_CLARIFY"],
            },
            "quarantine": "仅独立安全员可读 JSON 的 restricted_preview_text，copy=true 返回脱敏 PNG，禁下载且不可缓存。",
            "audit": "启用执行面时分页返回 items 和 pagination，兼容模式可返回数组。",
            "safety": {
                "mode": "SIMULATION",
                "real_remote_writes": 0,
                "can_enter_acceptance": False,
                "counts_as_success": False,
            },
        }
        from pydantic import TypeAdapter
        from ..node import wire

        for name in ("ExecutionNodeStatus", "NodeDeploymentMode", "DispatchMode",
                     "BrowserRunnerMode", "BrowserProfilePolicy"):
            schema["components"]["schemas"][name] = TypeAdapter(getattr(wire, name)).json_schema()
        schema["x-execution-node-egolite"] = {
            "dispatch": ["LOCAL_TICK", "TEMPORAL"],
            "profile": "ISOLATED_EPHEMERAL",
            "cursor": "Ignore node-* for Last-Event-ID. Refresh the authorized execution snapshot.",
            "errors": "Async blocks appear in last_node_error or last_browser_error. GET execution?raise_on_block=true returns the HTTP error envelope.",
            "retry": "Owner operations RETRY only for Ego Lite. Temporal delivery is reconciled by command_key.",
            "heartbeat_seconds": 15, "offline_seconds": 90,
        }
        schema["components"]["securitySchemes"]["NodeSignature"] = {
            "type": "apiKey", "name": "X-Node-Signature", "in": "header",
            "description": "Per-node HMAC over method, node id, path, Unix seconds, nonce and body. Requires X-Node-Id, X-Node-Time, X-Node-Nonce.",
        }
        for path, operations in schema["paths"].items():
            if path.startswith("/v2/internal/nodes/"):
                post = operations["post"]
                post["security"] = [{"NodeSignature": []}]
                for header in ("X-Node-Id", "X-Node-Time", "X-Node-Nonce"):
                    post.setdefault("parameters", []).append(
                        {"name": header, "in": "header", "required": True, "schema": {"type": "string"}}
                    )
    if sandbox:
        schema["components"]["securitySchemes"]["SandboxActor"] = {
            "type": "apiKey",
            "in": "header",
            "name": "X-Actor-Id",
            "description": "仅 dev/test 且显式开启沙箱认证",
        }
        for path, item in schema["paths"].items():
            for operation in item.values():
                if "security" in operation and path != "/v2/auth/logout" and not path.startswith("/v2/internal/"):
                    operation["security"].append({"SandboxActor": []})
    stream = schema["paths"]["/v2/tasks/{task_id}/events"]["get"]
    stream["x-sse-events"] = {}
    for name, model in s.SSE_DATA.items():
        schema["components"]["schemas"][model.__name__] = model.model_json_schema()
        stream["x-sse-events"][name] = {"$ref": f"#/components/schemas/{model.__name__}"}
    schema["components"]["schemas"]["Error"]["properties"]["code"]["enum"] = [
        code for codes in CODES.values() for code in codes
    ]
    schema["x-error-codes"] = {str(k): v for k, v in CODES.items()}
