"""No credentials on command line. Use only a preconfigured read-only libpq service."""

import json
import os
from pathlib import Path
import re
import resource
import sys

import psycopg


def main():
    task, start, stop = sys.argv[1:]
    if (
        not re.fullmatch("[a-f0-9]{32}", task)
        or task == "3b6fe38d4721446c9ca52461bca26929"
        or os.getenv("PGSERVICE") != "ot190_2471_receipt_audit"
        or not all(
            re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|\+08:00)", t)
            for t in (start, stop)
        )
    ):
        raise ValueError()
    for key in ("PGPASSWORD", "PGOPTIONS"):
        os.environ.pop(key, None)
    sql = Path(__file__).with_name("audit-190.sql").read_text()
    sql = "WITH bounds AS (" + sql.split("WITH bounds AS (", 1)[1].split("ROLLBACK;")[0]
    for key in ("task", "start", "stop"):
        sql = sql.replace(":'" + key + "'", "%s")
    with psycopg.connect(
        host="127.0.0.1",
        hostaddr="127.0.0.1",
        port=15433,
        user="ot190_audit",
        dbname="ot190_2471_receipt",
        connect_timeout=4,
        autocommit=True,
    ) as db:
        db.execute("BEGIN READ ONLY")
        try:
            db.execute("SET LOCAL search_path = pg_catalog, public")
            db.execute("SET LOCAL statement_timeout = '4s'")
            db.execute("SET LOCAL lock_timeout = '500ms'")
            db.execute("SET LOCAL row_security = off")
            if db.execute(
                "SELECT current_database(), current_setting('transaction_read_only'), current_setting('is_superuser')"
            ).fetchone() != ("ot190_2471_receipt", "on", "off"):
                raise ValueError()
            result = db.execute(sql, (task, start, stop)).fetchone()[0]
        finally:
            db.execute("ROLLBACK")
    keys = (
        "tasks",
        "samples",
        "audit_rows",
        "review_events",
        "reviewed_samples",
        "unmatched",
    )
    if (
        not all(type(result[k]) is int and result[k] >= 0 for k in keys)
        or result["audit_coverage"] not in ("COMPLETE", "INCOMPLETE", "UNVERIFIED")
        or (result["hit_rows"] is not None and type(result["hit_rows"]) is not int)
    ):
        raise ValueError()
    print(json.dumps({k: result[k] for k in (*keys, "hit_rows", "audit_coverage")}))


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        main()
    except Exception:
        print('{"audit_coverage":"UNVERIFIED","hit_rows":null}')
        raise SystemExit(1)
