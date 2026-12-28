"""Offline mn01 protocol check only. Never submit a prompt or load login data."""

import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

import httpx


POLICY = {
    "plugin": [],
    "mcp": {},
    "memory": {"enabled": False},
    "hooks": {"enabled": False},
    "chromeDefaultEnabled": False,
    "browserDefaultEnabled": False,
    "permission": {"*": "deny"},
    "tools": {"*": False},
}


def require(ok):
    if not ok:
        raise ValueError("unverified engineer policy")


def inspect(client, root):
    deny = [
        {"permission": permission, "pattern": pattern, "action": "deny"}
        for permission, pattern in (
            ("*", "*"),
            ("external_directory", "*"),
            ("external_directory", f"{root}/data/engineer/tool-output/*"),
        )
    ]

    def get(path):
        return client.get(path).raise_for_status().json()

    config = get("/config")
    require(all(config.get(k) == v for k, v in POLICY.items()))
    require(get("/session") == [] and get("/mcp") == {})
    require(get("/plugin/installed") == {"plugins": []})
    (agent,) = [a for a in get("/agent") if a["name"] == "ot-review"]
    require(agent["permission"][-3:] == deny)
    require(agent["model"] == {"providerID": "engineer_local_h200", "modelID": "DeepSeek-Flash"})
    session = client.post("/session", json={"permission": deny}).raise_for_status().json()
    sid = session["id"]
    require(re.fullmatch(r"ses_[a-zA-Z0-9]+", sid) and "parentID" not in session)
    require(session["directory"] == str(root) and session["permission"] == deny)
    current = get(f"/session/{sid}")
    require(current["id"] == sid and current["permission"] == deny)
    require(current["directory"] == str(root) and not current.get("parentID"))
    require(get(f"/session/{sid}/message") == [])
    tools = get("/experimental/tool?provider=engineer_local_h200&model=DeepSeek-Flash")
    require(isinstance(tools, list))
    # This endpoint lists model tools. It cannot attest the session's callable set.
    return {
        "fresh_session": True,
        "deny_tail": True,
        "global_tools_disabled": True,
        "model_tools": len(tools),
        "provider_connected": "engineer_local_h200" in get("/provider")["connected"],
    }


def probe():
    binary = Path.home() / ".engineer/bin/engineer"
    with tempfile.TemporaryDirectory(dir=Path("/tmp").resolve(), prefix="ot-engineer-") as tmp:
        root = Path(tmp)
        (root / "engineer.json").write_text(json.dumps(POLICY))
        agents = root / ".engineer/agents"
        agents.mkdir(parents=True)
        (agents / "ot-review.md").write_text(f"""---
description: Independent synthetic reviewer
mode: primary
model: engineer_local_h200/DeepSeek-Flash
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
        env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "TMPDIR": tmp}
        for key in ("DATA", "CONFIG", "STATE", "CACHE"):
            env[f"XDG_{key}_HOME"] = f"{tmp}/{key.lower()}"
        policy = f"""(version 1)(allow default)(deny network*)
        (allow network-bind network-inbound (local ip "localhost:*"))
        (deny file-write*)(allow file-write* (subpath "{root}"))
        (deny process-exec)(allow process-exec (literal (param "BIN")))
        (deny file-read* (subpath "/Users") (subpath "/private/tmp"))
        (allow file-read* (literal (param "BIN")) (subpath "{root}")
            (subpath "/System") (subpath "/usr/lib") (subpath "/usr/share")
            (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random"))"""
        cmd = ["/usr/bin/sandbox-exec", "-D", f"BIN={binary}", "-p", policy, str(binary)]
        opts = dict(cwd=root, env=env, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        require(subprocess.check_output([*cmd, "--version"], timeout=5, **opts).strip() == b"1.9.6")
        raw = subprocess.check_output([*cmd, "debug", "agent", "ot-review"], timeout=10, **opts)
        require(json.loads(raw)["tools"] == {})
        with (root / "startup").open("wb") as out:
            server = subprocess.Popen(
                [*cmd, "serve", "--no-chrome", "--hostname", "127.0.0.1", "--port", "0"],
                stdout=out,
                **opts,
            )
            try:
                for _ in range(100):
                    match = re.search(rb"127\.0\.0\.1:(\d+)", (root / "startup").read_bytes())
                    if match:
                        break
                    require(server.poll() is None)
                    time.sleep(0.05)
                require(match and server.poll() is None)
                url = f"http://127.0.0.1:{int(match[1])}"
                with httpx.Client(base_url=url, trust_env=False, timeout=4) as client:
                    return inspect(client, root)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == "__main__":
    try:
        print(json.dumps({"status": "DEGRADED", **probe()}))
    except Exception:
        print('{"status":"DEGRADED","reason":"unverified policy"}')
    raise SystemExit(1)
