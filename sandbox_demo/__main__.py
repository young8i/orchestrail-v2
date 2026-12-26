"""One-shot exercise or interactive worker and API on a private temporary database."""

import argparse
import json
import os
import tempfile
import threading
from uuid import uuid4


def demo(app, single=False):
    from fastapi.testclient import TestClient
    from orchestrail_v2.api.engine import tick
    from orchestrail_v2.persistence.models import ProjectRow

    factory = app.state.session_factory
    if single:
        with factory.begin() as db:
            project = db.get(ProjectRow, "mall-core")
            project.repos_json = json.dumps(
                [v for v in json.loads(project.repos_json) if v["repo_key"] != "shop-web"]
            )
    with TestClient(
        app, base_url="http://testserver/v2/", headers={"X-Actor-Id": "wang"}
    ) as client:

        def post(path, **body):
            return (
                client.post(path, json=body, headers={"Idempotency-Key": uuid4().hex})
                .raise_for_status()
                .json()
            )

        def view():
            return client.get(path + "/execution").raise_for_status().json()

        path = (
            "tasks/"
            + post("tasks", project_id="mall-core", title="订单状态", goal="显示 paid")["task_id"]
        )
        post(
            path + "/revisions",
            mode="SUBMIT_INITIAL",
            expected_state_version=1,
            delivery_mode="REAL" if app.state.pilot else "SIMULATION",
            goal="显示 paid",
            acceptance_criteria=[dict(id="paid", title="查看订单状态", expected="paid")],
        )
        tick(factory)
        task = client.get(path).raise_for_status().json()
        decision = task["open_decisions"][0]
        plan = task["plan_versions"][-1]
        payload = {
            k: plan[k]
            for k in ("plan_version_id", "testcase_digest", "confirmed_repos", "repo_baselines")
        }
        post(
            "decisions/" + decision["id"] + "/resolve",
            expected_state_version=view()["state_version"],
            expected_todo_version=decision["todo_version"],
            action="CONFIRM",
            payload=payload,
        )
        tick(factory)
        post(
            path + "/repo-write-grants",
            expected_state_version=view()["state_version"],
            repo_keys=payload["confirmed_repos"],
            reason="本地演练",
        )
        for _ in range(5):
            tick(factory)
            if view()["stage"] == "PREFLIGHT":
                break
        if not app.state.pilot:
            print(view())
        pre = post(path + "/delivery-preflight", expected_state_version=view()["state_version"])
        if app.state.pilot:
            from orchestrail_v2.api.lab import git

            binding = {k: pre[k] for k in ("preflight_id", "binding_hash")}
            approved = post(
                "decisions/" + pre["decision_id"] + "/resolve",
                action="CONFIRM_REAL_DELIVERY",
                expected_state_version=pre["state_version"],
                expected_todo_version=1,
                payload=binding,
            )
            result = post(
                path + "/deliveries/execute",
                expected_state_version=approved["state_version"],
                decision_id=pre["decision_id"],
                **binding,
            )
            w = client.get(path + "/acceptance-workspace").raise_for_status().json()
            assert w["can_submit_acceptance"]
            assert client.get(
                "http://testserver" + w["preview_service"]["preview_path"] + "api/order"
            ).json() == {"status": "paid"}
            for row in result["repositories"]:
                bare = app.state.pilot.bare(w["run_id"], row["repo_key"])
                assert git(bare, "rev-parse", row["source_branch"]) == row["tested_commit"]
                assert len(json.loads((bare / "mrs.json").read_text())) == 1
            post(
                "decisions/" + w["acceptance_decision_id"] + "/resolve",
                action="ACCEPT_PASS",
                expected_state_version=w["state_version"],
                expected_todo_version=w["acceptance_todo_version"],
            )
            closed = client.get(path + "/retention").raise_for_status().json()
            assert closed["closure_state"] == "COMPLETED"
            print(
                json.dumps(
                    dict(
                        mode="REAL",
                        transport="bare+MockTransport",
                        local_writes=result["real_remote_writes"],
                        repositories=len(result["repositories"]),
                        closure=closed["closure_state"],
                    )
                )
            )
            return
        result = post(
            path + "/deliveries/simulate",
            expected_state_version=pre["state_version"],
            **{k: pre[k] for k in ("preflight_id", "decision_id", "binding_hash")},
        )
        assert result["real_remote_writes"] == 0 and result["can_enter_acceptance"] is False
        print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--single", action="store_true")
    parser.add_argument("--port", type=int, default=8012)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="orchestrail-") as root:
        os.environ.update(
            ORCHESTRAIL_ENV="dev",
            ORCHESTRAIL_ALLOW_SANDBOX_AUTH="true",
            ORCHESTRAIL_EXECUTION="true",
            ORCHESTRAIL_LAB=root,
            ORCHESTRAIL_LOCAL_PILOT="true" if args.pilot else "false",
            ORCHESTRAIL_DATABASE_URL="sqlite:///" + root + "/demo.db",
        )
        os.environ.pop("ORCHESTRAIL_MINIO", None)
        os.environ.pop("ORCHESTRAIL_DOCKER_IMAGE", None)
        from orchestrail_v2.api.app import app
        from orchestrail_v2.api.engine import tick

        if not args.serve:
            return demo(app, args.single)
        import uvicorn

        stop = threading.Event()

        def runner():
            while not stop.wait(2):
                tick(app.state.session_factory)

        thread = threading.Thread(target=runner)
        thread.start()
        try:
            uvicorn.run(app, host="127.0.0.1", port=args.port)
        finally:
            stop.set()
            thread.join()
            app.state.engine.dispose()


if __name__ == "__main__":
    main()
