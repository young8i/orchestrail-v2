"""Explicit synthetic transport for the isolated 196 acceptance harness. Never install on a live worker."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import tempfile
import threading
import time
from orchestrail_v2.ai.drivers import engineer as eng
from orchestrail_v2.ai.drivers.offline import DeterministicExecutor
from orchestrail_v2.ai import port
from orchestrail_v2.ai.drivers.live import Failure


def check(ok):
    if not ok:
        raise ValueError("fixture check failed")


def contains(payload, value):
    if isinstance(value, str):
        return payload in value
    if isinstance(value, list):
        return any(contains(payload, x) for x in value)
    if isinstance(value, dict):
        return any(contains(payload, x) for x in value.values())
    return False


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        server.calls += 1
        doc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not (
            self.path == "/v1/chat/completions"
            and server.calls == 1
            and doc.get("model") == "text-model"
            and doc.get("stream") is True
            and not doc.get("tools")
            and not doc.get("functions")
            and not self.headers.get("Authorization")
            and contains(server.payload, doc.get("messages"))
        ):
            self.send_error(400)
            return
        server.empty_tools = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if server.delay:
            server.started.set()
            time.sleep(1)
            return
        data = dict(
            id="fixture",
            created=int(time.time()),
            object="chat.completion.chunk",
            model="text-model",
        )
        for part in [
            dict(
                choices=[
                    dict(
                        index=0,
                        delta={
                            "role": "assistant",
                            "content": json.dumps(server.output),
                        },
                        finish_reason=None,
                    )
                ]
            ),
            dict(
                choices=[dict(index=0, delta={}, finish_reason="stop")],
                usage=dict(prompt_tokens=301, completion_tokens=16, total_tokens=317),
            ),
        ]:
            self.wfile.write(b"data: " + json.dumps(data | part).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


class LocalDemo:
    def __init__(self):
        self.sessions = set()
        self.roles = []
        self.started = threading.Event()
        self.delay = False

    def provider(self, deadline, valid):
        return self.transport

    def transport(self, args, data, deadline, valid):
        role = args[4]
        payload = json.loads(data)
        ctx = json.loads(payload["messages"][1]["content"])
        check(
            payload["response_format"]["json_schema"]["strict"]
            and payload["model"] == eng.MODEL
        )
        if role == "ot-review":
            check(
                "files" not in ctx
                and "diffs" in ctx
                and set(ctx["diffs"]) == {"order-api", "shop-web"}
            )
        else:
            check("diffs" not in ctx)
        answer = {
            "ot-plan": DeterministicExecutor().execute_plan,
            "ot-code": DeterministicExecutor().execute_coding,
            "ot-review": DeterministicExecutor().execute_review,
        }[role](ctx)
        with (
            tempfile.TemporaryDirectory(dir="/private/tmp") as tmp,
            HTTPServer(("127.0.0.1", 0), Stub) as server,
        ):
            server.payload = data.decode().strip()
            server.output = answer
            server.calls = 0
            server.delay = self.delay
            server.started = self.started
            server.empty_tools = False
            root = Path(tmp)
            cfg = {
                "agent": {
                    k: {"disable": True} for k in ["title", "summary", "compaction"]
                },
                "compaction": {"auto": False, "prune": False},
                "plugin": [],
                "mcp": {},
                "memory": {"enabled": False},
                "hooks": {"enabled": False},
                "chromeDefaultEnabled": False,
                "browserDefaultEnabled": False,
                "permission": {"*": "deny"},
                "tools": {"*": False},
                "autoupdate": False,
                "provider": {
                    "engineer": {
                        "npm": "@ai-sdk/openai-compatible",
                        "name": "synthetic",
                        "options": {
                            "baseURL": f"http://127.0.0.1:{server.server_port}/v1"
                        },
                        "models": {"text-model": {"name": "text-model"}},
                    }
                },
            }
            (root / "engineer.json").write_text(json.dumps(cfg))
            agents = root / ".engineer/agents"
            agents.mkdir(parents=True)
            (agents / (role + ".md")).write_text(f"""---
description: Isolated synthetic protocol verification
mode: primary
model: {eng.MODEL}
permission:
  "*": deny
  external_directory:
    "*": deny
    "{root}/data/engineer/tool-output/*": deny
tools:
  "*": false
---
Return JSON only.
""")

            def invoke(argv, stdin=b""):
                return eng.process(
                    root, argv, stdin, deadline, valid, loopback=server.socket
                )

            effective = json.loads(invoke(("debug", "config")))
            check(all(effective.get(k) == v for k, v in cfg.items() if k != "agent"))
            agent = json.loads(invoke(("debug", "agent", role)))
            check(
                agent["tools"] == {}
                and agent["model"] == dict(providerID="engineer", modelID="text-model")
            )
            check(
                agent["permission"][-3:]
                == [
                    dict(action="deny", permission=p, pattern=q)
                    for p, q in [
                        ("*", "*"),
                        ("external_directory", "*"),
                        ("external_directory", f"{root}/data/engineer/tool-output/*"),
                    ]
                ]
            )
            thread = threading.Thread(
                target=server.serve_forever, args=(0.05,), daemon=True
            )
            thread.start()
            try:
                raw = invoke(args, data)
            finally:
                server.shutdown()
                thread.join(2)
            check(server.calls == 1 and server.empty_tools)
            sid = json.loads(raw.splitlines()[0])["sessionID"]
            check(sid not in self.sessions)
            self.sessions.add(sid)
            self.roles.append(role)
            return raw


def cancellation():
    local = LocalDemo()
    local.delay = True
    argv, data = eng.invocation(
        dict(
            model=eng.MODEL,
            messages=[
                {},
                dict(
                    content=json.dumps(
                        dict(goal="fixture", reason=None, repos={}, criteria=[])
                    )
                ),
            ],
            response_format={"json_schema": {"strict": True}},
        ),
        port.PLANNER,
    )
    try:
        local.transport(
            argv, data, time.monotonic() + 20, lambda: not local.started.is_set()
        )
    except Failure as exc:
        check(exc.code == port.FENCE and local.started.is_set())
        print("inflight_stop", True, flush=True)
        return
    raise ValueError
