"""Only temporary private PG16 clusters, never an existing database URL."""

import os
import shutil
import subprocess
import sys
import tempfile

import pytest
from orchestrail_v2.persistence.models import Base
from sqlalchemy import create_engine, inspect, text


@pytest.fixture(scope="module")
def cluster():
    if (
        not shutil.which("initdb")
        or " 16." not in subprocess.check_output(["initdb", "--version"], text=True)
        or os.getuid() == 0
    ):
        pytest.skip("requires PG16 bin on PATH and non-root user")
    with tempfile.TemporaryDirectory(dir="/tmp") as root:
        data = root + "/data"
        subprocess.run(
            ["initdb", "-D", data, "-U", "wave0", "-A", "trust", "--locale=C", "-E", "UTF8"], check=True
        )
        ctl = ["pg_ctl", "-D", data, "-w"]
        subprocess.run(
            [*ctl, "-l", root + "/log", "-o", f"-h '' -k {root} -p 55442", "start"], check=True
        )
        url = f"postgresql+psycopg://wave0@/postgres?host={root}&port=55442"
        engine = create_engine(url)
        try:
            env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCHESTRAIL_", "PG"))}
            env.update(
                ORCHESTRAIL_DATABASE_URL=url,
                ORCHESTRAIL_ENV="test",
                ORCHESTRAIL_ALLOW_SANDBOX_AUTH="true",
            )
            for command in (
                "upgrade head",
                "upgrade head",
                "downgrade base",
                "upgrade 0001",
                "upgrade head",
                "downgrade 0003",
                "upgrade head",
                "check",
            ):
                subprocess.run([sys.executable, "-m", "alembic", *command.split()], check=True, env=env)
                if command == "upgrade 0001":
                    with engine.begin() as conn:
                        conn.execute(
                            text(
                                "INSERT INTO projects (id,org_id,name,policy_version,policy_updated_at,readiness_status,repos_json,checks_json) VALUES ('legacy','legacy','legacy','policy',now(),'READY','[]','[]')"
                            )
                        )
                        conn.execute(
                            text(
                                "INSERT INTO tasks (id,org_id,project_id,owner_user_id,owner_name,title,external_source,current_revision_id,state_version,stage_label,closure_state,updated_at) VALUES ('old','legacy','legacy','u','u','old','','r',1,'RUNNING','OPEN',now())"
                            )
                        )
                        conn.execute(
                            text(
                                "INSERT INTO task_revisions(id,task_id,revision_no,goal,pinned_policy_release_id,fix_rounds_used,fix_rounds_limit,acceptance_criteria_json) VALUES ('r','old',1,'goal','policy',0,3,'[]')"
                            )
                        )
            with engine.connect() as conn:
                assert conn.dialect.server_version_info[0] == 16
                assert conn.scalar(text("SELECT goal FROM task_revisions WHERE id='r'")) == "goal"
                assert set(inspect(conn).get_table_names()) == set(Base.metadata.tables) | {
                    "alembic_version"
                }
            yield engine, env
        finally:
            engine.dispose()
            subprocess.run([*ctl, "stop", "-m", "fast"], check=True)
