"""Exercise a real delivery ledger through both upgrades and safe downgrades."""

import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, inspect, text

from test_generic_gitlab_flow import flow
from test_generic_gitlab_server import REPO, server as loopback

server = loopback


@pytest.mark.parametrize("postgres", [False, True])
def test_target_lengths_and_lossless_downgrade(server, monkeypatch, postgres, request):
    if postgres:
        engine, env = request.getfixturevalue("cluster")
        assert engine.dialect.server_version_info[:2] == (16, 16)
    else:
        url = "sqlite:///" + str(server.root / "control.db")
        engine = create_engine(url)
        env = dict(os.environ, ORCHESTRAIL_DATABASE_URL=url)

    def migrate(action, revision, *, reject=False):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", action, revision],
            capture_output=True,
            env=env,
            timeout=30,
            shell=False,
        )
        if reject:
            assert (
                result.returncode
                and b"delivery target branch exceeds 64 characters" in result.stderr
            )
        else:
            assert result.returncode == 0

    def check(revision, width, target):
        with engine.connect() as connection:
            metadata = inspect(connection)
            table = "delivery_repositories"
            assert connection.scalar(text("select version_num from alembic_version")) == revision
            column = next(c for c in metadata.get_columns(table) if c["name"] == "target_branch")
            assert column["type"].length == width and column["nullable"] is False
            assert len(metadata.get_check_constraints(table)) == 1
            assert {i["name"] for i in metadata.get_indexes(table) if not i["unique"]} == {
                "ix_delivery_repositories_delivery_id",
                "ix_delivery_repositories_task_id",
            }
            assert len(metadata.get_foreign_keys(table)) == 3
            assert len(metadata.get_unique_constraints(table)) == 1
            assert connection.scalars(
                text("select target_branch from delivery_repositories")
            ).all() == [target]
            assert connection.scalar(text("select count(*) from delivery_attempts")) == 2

    def branch(size):
        return "release/" + "r" * (size - len("release/"))

    def update(value):
        with engine.begin() as db:
            assert (
                db.execute(
                    text("update delivery_repositories set target_branch = :ref"), {"ref": value}
                ).rowcount
                == 1
            )

    if postgres:
        migrate("downgrade", "0007")
    else:
        migrate("upgrade", "0007")
    server.targets[REPO] = branch(64)
    with flow(server, monkeypatch, enabled=False, pg=(engine, env) if postgres else None) as w:
        w.start(False)
        result = w.step("deliveries/simulate", **w.fields)
        assert result["repositories"][0]["target_branch"] == branch(64)
        assert not server.writes
    check("0007", 64, branch(64))
    migrate("upgrade", "0008")
    check("0008", 240, branch(64))
    for length in (65, 82, 240):
        update(branch(length))
        check("0008", 240, branch(length))
        migrate("downgrade", "0007", reject=True)
        check("0008", 240, branch(length))
    update(branch(64))
    migrate("downgrade", "0007")
    check("0007", 64, branch(64))
    migrate("upgrade", "0008")
    check("0008", 240, branch(64))
    if not postgres:
        engine.dispose()
