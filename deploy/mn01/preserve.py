"""Read-only invariants, executed using the installed worker's service injection."""

import hashlib
import json
import logging
import os
import resource
import sys
from pathlib import Path
from sqlalchemy import create_engine, text
from orchestrail_v2.infra.gitlab import LiveGitLab


def snapshot():
    base = Path(__file__).resolve().parents[3] / "release-c16b30e/deploy/mn01"
    sys.path.insert(0, str(base))
    import run

    run.configure("worker")
    git = LiveGitLab()
    result = {}
    with git.http:
        for key, project in git.projects.items():
            url = f"projects/{project['id']}/"
            mr = git.get(key, url + "merge_requests/1", True)
            assert (
                mr["iid"] == 1
                and mr["state"] == "opened"
                and mr["target_branch"] == "main"
            )
            assert (
                mr["source_branch"] == "orchestrail/bc300ddab8d346e1973817a63bcbd374-1"
            )
            head = git.get(
                key,
                url
                + "repository/branches/orchestrail%2Fbc300ddab8d346e1973817a63bcbd374-1",
                True,
            )
            assert head["commit"]["id"] == mr["sha"]
            result[key] = [
                mr["sha"],
                git.get(key, url + "repository/branches/main", True)["commit"]["id"],
            ]
        result["archived"] = git.get(
            "order-api", "projects/mall-core%2Fmall-gateway", True
        )["archived"]
    engine = create_engine(
        os.environ["ORCHESTRAIL_DATABASE_URL"],
        connect_args={
            "options": "-c default_transaction_read_only=on -c statement_timeout=2500"
        },
    )
    with engine.connect() as db:
        result["pg"] = db.scalar(text("show server_version_num"))
        result["state"] = list(
            db.execute(
                text("""
            select t.stage_label,t.state_version,d.status,d.real_remote_writes,d.can_enter_acceptance,
            q.status,l.id,l.status,l.expires_at from tasks t
            join deliveries d on t.active_run_id=d.run_id
            join decisions q on q.task_id=t.id
            join test_service_leases l on l.task_id=t.id
            where t.id='3b6fe38d4721446c9ca52461bca26929' and d.id='8ccb3a0809e44d91b9635031ee8cb128'
            and q.id='e6c0a64b1dca4f1081f6516b789e6d46' and l.id='5a108c2d941b4ca8a877b243187976f4'
        """)
            ).one()
        )
        artifacts = db.execute(
            text(
                "select id,sha256,sanitization_status from artifacts where task_id='3b6fe38d4721446c9ca52461bca26929' order by id"
            )
        ).all()
        result["artifacts"] = [
            len(artifacts),
            hashlib.sha256(str(artifacts).encode()).hexdigest(),
        ]
        result["audit_visible"] = db.scalar(
            text("select has_table_privilege(current_user,'control_audit','SELECT')")
        )
        result["security_roles"] = db.scalar(
            text(
                "select count(*) from project_roles where project_id='mall-core' and role='INDEPENDENT_SECURITY'"
            )
        )
    print(json.dumps(result, default=str, sort_keys=True))


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    try:
        snapshot()
    except Exception as exc:
        import traceback

        print(
            type(exc).__name__,
            [
                (Path(x.filename).name, x.lineno)
                for x in traceback.extract_tb(exc.__traceback__)[-3:]
            ],
        )
        sys.exit(1)
