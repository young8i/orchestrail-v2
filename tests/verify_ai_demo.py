"""Run the built-in two-repo demo using only synthetic local inference transports."""

import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import pytest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("driver", choices=("openai_compat", "cli_agent"))
    driver = parser.parse_args().driver
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
        for k in tuple(os.environ):
            if k.startswith("ORCHESTRAIL_"):
                patch.delenv(k)
        from test_ai_executor_contract import adapter, gateway, no_keys, KEY, TOKEN

        no_keys.__wrapped__(patch)
        local = gateway.__wrapped__(patch)
        http = next(local)
        try:
            if driver == "cli_agent":
                adapter(Path(tmp), patch)
            patch.setenv("ORCHESTRAIL_AI_EXECUTOR", driver)
            allow = {"HOME", "PATH", "TMPDIR", "LANG", "LC_ALL"}
            env = {
                k: v for k, v in os.environ.items() if k in allow or k.startswith("ORCHESTRAIL_AI_")
            }
            result = subprocess.run(
                [sys.executable, "-m", "sandbox_demo"],
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if (
                result.returncode
                or KEY in result.stdout + result.stderr
                or TOKEN in result.stdout + result.stderr
            ):
                raise SystemExit("Local demo failed or unsafe output suppressed")
            view, delivery = result.stdout.split("\n", 1)
            snapshot = ast.literal_eval(view)
            assert snapshot["phase"] == "PREFLIGHT" and snapshot["executor_mode"] == driver
            assert snapshot["confirmed_repos"] == ["order-api", "shop-web"]
            assert len(http.calls) == (3 if driver == "openai_compat" else 0)
            receipt = json.loads(delivery)
            assert receipt["real_remote_writes"] == 0
            print(
                json.dumps(
                    dict(
                        driver=driver,
                        phase=snapshot["phase"],
                        repos=snapshot["confirmed_repos"],
                        model=snapshot["model_id"],
                        usage=snapshot["token_usage"],
                        fixture_cost_usd=snapshot["cost_usd"],
                        duration_ms=[s["duration_ms"] for s in snapshot["sanitized_trace_steps"]],
                        mode=receipt["mode"],
                        real_remote_writes=0,
                    )
                )
            )
        finally:
            local.close()


if __name__ == "__main__":
    main()
