"""Canonical catalog, effective access contract and snapshot invariants for ot196."""

import hashlib
import json
import re

from injection import require
from m1_pg import OWNER
from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.persistence.models import Base

API, WORKER, REVIEW = "ot196_api", "ot196_worker", "ot196_review"
ACTIVE = "('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')"

CATALOG = {
    "columns": """SELECT c.relname,a.attnum,a.attname,format_type(a.atttypid,a.atttypmod),
        a.attnotnull,pg_get_expr(d.adbin,d.adrelid),a.attgenerated,a.attidentity,
        a.attcollation::regcollation::text
        FROM pg_class c JOIN pg_attribute a ON c.oid=a.attrelid
        LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
        WHERE c.relnamespace='public'::regnamespace AND c.relkind='r' AND
        a.attnum>0 AND NOT a.attisdropped ORDER BY 1,2""",
    "constraints": """SELECT conrelid::regclass::text,conname,pg_get_constraintdef(oid),convalidated
        FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1,2""",
    "indexes": """SELECT t.relname,c.relname,pg_get_indexdef(c.oid),i.indisvalid,i.indisready
        FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid JOIN pg_class t ON t.oid=i.indrelid
        WHERE t.relnamespace='public'::regnamespace ORDER BY 1,2""",
    "triggers": """SELECT tgrelid::regclass::text,tgname,pg_get_triggerdef(t.oid),tgenabled
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        WHERE c.relnamespace='public'::regnamespace AND NOT tgisinternal ORDER BY 1,2""",
    "functions": """SELECT proname,pg_get_functiondef(oid),pg_get_userbyid(proowner),proacl::text
        FROM pg_proc WHERE pronamespace='public'::regnamespace ORDER BY 1,2""",
    "sequences": """SELECT sequencename,sequenceowner,data_type,start_value,min_value,max_value,
        increment_by,cycle,cache_size FROM pg_sequences WHERE schemaname='public' ORDER BY 1""",
    "objects": """SELECT relname,relkind,pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity
        FROM pg_class WHERE relnamespace='public'::regnamespace ORDER BY 1""",
}

ACL = """WITH permissions(object,field,acl) AS (
    SELECT relname::text,'',relacl FROM pg_class WHERE relnamespace='public'::regnamespace
    UNION ALL SELECT c.relname,a.attname,a.attacl FROM pg_attribute a JOIN pg_class c
        ON c.oid=a.attrelid WHERE c.relnamespace='public'::regnamespace
    UNION ALL SELECT '@database','',coalesce(datacl,acldefault('d',datdba))
        FROM pg_database WHERE datname=current_database()
    UNION ALL SELECT '@schema','',coalesce(nspacl,acldefault('n',nspowner))
        FROM pg_namespace WHERE nspname='public')
    SELECT object,field,CASE WHEN grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(grantee) END,
        privilege_type,is_grantable,pg_get_userbyid(grantor)
    FROM permissions CROSS JOIN LATERAL aclexplode(acl)
    WHERE grantee NOT IN ('ot196_owner'::regrole,'pg_database_owner'::regrole)
    ORDER BY 1,2,3,4"""


def expected(tables, sequences, review, onboarding=False):
    grants = {("@schema", "", "PUBLIC", "USAGE", False, "pg_database_owner")}

    def add(role, name, rights, field=""):
        grants.update(
            (name, field, role, right, False, OWNER) for right in rights.split()
        )

    for role in (API, WORKER):
        add(role, "@database", "CONNECT")
        for name in tables:
            if name == "sessions" and role == WORKER:
                continue
            rights = "SELECT INSERT UPDATE DELETE"
            if name in ("users", "project_roles", "alembic_version"):
                rights = "SELECT"
            if name == "control_audit":
                rights = "SELECT INSERT"
            if name == "node_nonces":
                rights = "SELECT INSERT DELETE"
            add(role, name, rights)
        add(role, "project_roles", "UPDATE", "user_id")
        for name in sequences:
            add(role, name, "USAGE SELECT")
    if review:
        add(REVIEW, "@database", "CONNECT")
        for name in (
            "sessions",
            "users",
            "projects",
            "project_roles",
            "tasks",
            "artifacts",
        ):
            add(REVIEW, name, "SELECT")
        add(REVIEW, "control_audit", "INSERT")
        add(REVIEW, "artifacts", "UPDATE", "id")
    if onboarding:
        from service import ROLE_OWNER

        add(ROLE_OWNER, "project_roles", "SELECT INSERT DELETE")
        for field in ("id", "org_id", "readiness_status"):
            add(ROLE_OWNER, "projects", "SELECT", field)
        for field in ("id", "org_id", "oidc_issuer", "oidc_subject"):
            add(ROLE_OWNER, "users", "SELECT", field)
    return grants


def roles(db, review, onboarding=False):
    actual = db.exec_driver_sql(
        """SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'"""
    ).scalars()
    allowed = {OWNER, API, WORKER} | ({REVIEW} if review else set())
    if onboarding:
        from service import ROLE_OWNER

        allowed.add(ROLE_OWNER)
    require(set(actual) == allowed)
    require(
        not db.exec_driver_sql("""SELECT EXISTS (
        SELECT FROM pg_roles WHERE rolname !~ '^pg_' AND rolname<>'ot196_owner'
          AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
               OR rolcanlogin <> (rolname <> 'ot196_onboarding')
               OR (rolname = 'ot196_onboarding' AND rolinherit)
               OR rolconfig IS NOT NULL OR rolvaliduntil IS NOT NULL)
        UNION ALL SELECT FROM pg_auth_members WHERE pg_get_userbyid(member) !~ '^pg_'
        UNION ALL SELECT FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            WHERE c.relnamespace='public'::regnamespace AND t.tgenabled<>'O'
        UNION ALL SELECT FROM pg_default_acl
        UNION ALL SELECT FROM pg_db_role_setting WHERE setdatabase IN
          (0,(SELECT oid FROM pg_database WHERE datname=current_database()))
        UNION ALL SELECT FROM pg_namespace WHERE nspname='public'
          AND nspowner<>'pg_database_owner'::regrole
        UNION ALL SELECT FROM pg_namespace WHERE nspname !~ '^pg_'
          AND nspname NOT IN ('public','information_schema')
        UNION ALL SELECT FROM pg_largeobject_metadata
        UNION ALL SELECT FROM pg_extension WHERE extname<>'plpgsql')""").scalar_one()
    )


def consistent(db):
    # Explicit anti-joins also detect bad historical rows behind a VALID constraint.
    fks = db.exec_driver_sql("""SELECT conrelid::regclass::text,confrelid::regclass::text,
        string_agg(format('a.%%I IS NOT NULL',a.attname),' AND '),
        string_agg(format('a.%%I=b.%%I',a.attname,b.attname),' AND ')
        FROM pg_constraint c CROSS JOIN LATERAL unnest(conkey,confkey) k(x,y)
        JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.x
        JOIN pg_attribute b ON b.attrelid=c.confrelid AND b.attnum=k.y
        WHERE connamespace='public'::regnamespace AND contype='f' GROUP BY c.oid""").all()
    require(fks)
    for child, parent, present, join in fks:
        require(
            not db.exec_driver_sql(f"""SELECT EXISTS (SELECT FROM {child} a
            WHERE {present} AND NOT EXISTS (SELECT FROM {parent} b WHERE {join}))""").scalar_one()
        )
    require(
        not db.exec_driver_sql(f"""SELECT EXISTS (
        SELECT FROM tasks t LEFT JOIN task_revisions v ON v.task_id=t.id AND v.id=t.current_revision_id
        LEFT JOIN task_runs r ON r.id=t.active_run_id AND r.task_id=t.id AND r.revision_id=v.id
        WHERE v.id IS NULL OR t.active_run_id IS NOT NULL AND (r.id IS NULL OR r.status NOT IN {ACTIVE})
        UNION ALL SELECT FROM task_runs r JOIN tasks t ON r.task_id=t.id WHERE r.status IN {ACTIVE}
            AND t.active_run_id IS DISTINCT FROM r.id
        UNION ALL SELECT FROM outbox_commands o JOIN task_runs r ON r.id=o.run_id
            WHERE r.task_id<>o.task_id
        UNION ALL SELECT FROM decisions d JOIN task_runs r ON r.id=d.run_id
            WHERE (r.task_id,r.revision_id)<>(d.task_id,d.revision_id)
        UNION ALL SELECT FROM deliveries WHERE mode='SIMULATION'
            AND (real_remote_writes<>0 OR can_enter_acceptance))""").scalar_one()
    )


def version(db):
    return db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()


def width(db, value):
    require(
        tuple(
            db.exec_driver_sql("""SELECT character_maximum_length,is_nullable
        FROM information_schema.columns WHERE table_schema='public'
        AND table_name='delivery_repositories' AND column_name='target_branch'""").one()
        )
        == (value, "NO")
    )


def canonical(expression):
    # 16.16 reparses ANY(varchar[]::text[]) with a text cast on each literal
    # instead of one array cast. Keep every literal and the complete predicate.
    def expand(match):
        items = ", ".join(f"({item})::text" for item in match[1].split(", "))
        return "ARRAY[" + items + "]"

    return re.sub(
        r"\(ARRAY\[((?:'[A-Z_]+'::character varying(?:, )?)+)\]\)::text\[\]",
        expand,
        expression,
    )


def onboarding_functions(db):
    from service import ROLE_FUNCTIONS, ROLE_OWNER

    definitions = db.exec_driver_sql("""SELECT proname,pg_get_userbyid(proowner),proargnames,
        oidvectortypes(proargtypes),prosrc,proconfig,prorettype::regtype::text,l.lanname,
        prokind,provolatile,proisstrict,proleakproof,proparallel,proretset,pronargdefaults
        FROM pg_proc p JOIN pg_language l ON p.prolang=l.oid
        WHERE pronamespace='public'::regnamespace AND prosecdef""").all()
    require(len(definitions) == len(ROLE_FUNCTIONS) and {r[0] for r in definitions} == set(ROLE_FUNCTIONS))
    for name, *actual in definitions:
        args, body = ROLE_FUNCTIONS[name]
        require(actual == [
            ROLE_OWNER, list(args), ", ".join(["text"] * len(args)), body,
            ["search_path=pg_catalog, public"], "void", "plpgsql",
            "f", "v", False, False, "u", False, 0,
        ])
    grants = db.exec_driver_sql("""SELECT proname, pg_get_userbyid(grantee),
        pg_get_userbyid(grantor), privilege_type, is_grantable
        FROM pg_proc CROSS JOIN LATERAL aclexplode(coalesce(proacl,acldefault('f',proowner)))
        WHERE pronamespace='public'::regnamespace AND prosecdef""")
    require(set(grants) == {(name, who, ROLE_OWNER, "EXECUTE", False)
                            for name in ROLE_FUNCTIONS for who in (ROLE_OWNER, API)})


def objects(db, revision):
    meta = PrivateDict(
        {
            key: [tuple(row) for row in db.exec_driver_sql(query)]
            for key, query in CATALOG.items()
        }
    )
    for key in ("constraints", "indexes"):
        meta[key] = [
            (table, name, canonical(expression), *rest)
            for table, name, expression, *rest in meta[key]
        ]
    tables = set(Base.metadata.tables) | {"alembic_version"}
    if revision == "0005":
        tables.remove("node_nonces")
    require({name for name, kind, *_ in meta["objects"] if kind == "r"} == tables)
    require(
        all(
            kind in ("i", "S", "r") and owner == OWNER and not rls and not force
            for _, kind, owner, rls, force in meta["objects"]
        )
    )
    require(all(row[-1] for row in meta["constraints"]))
    require(all(ready and valid for *_, valid, ready in meta["indexes"]))
    require(all(row[-1] == "O" for row in meta["triggers"]))
    onboarding = revision == "0009"
    if onboarding:
        onboarding_functions(db)
        require([row[2:] for row in meta["columns"] if row[0] == "projects"
                 and row[2] == "onboarding"] == [("onboarding", "json", False, None, "", "", "-")])
    functions = dict(
        db.exec_driver_sql("""SELECT proname,prosrc FROM pg_proc
        WHERE pronamespace='public'::regnamespace AND NOT prosecdef
        AND proowner='ot196_owner'::regrole AND pronargs=0
        AND prorettype='trigger'::regtype""").all()
    )
    require(set(functions) == {"freeze_membership", "wave0_immutable", "wave0_notify"})
    require(len(meta["functions"]) == (5 if onboarding else 3))
    require(
        " ".join(functions["freeze_membership"].split())
        == "BEGIN RAISE EXCEPTION 'immutable'; END;"
    )
    require(
        " ".join(functions["wave0_immutable"].split())
        == "BEGIN RAISE EXCEPTION 'immutable record'; END"
    )
    triggers = {(t, name): definition for t, name, definition, _ in meta["triggers"]}
    for table, name, fn in (
        ("control_audit", "append_only", "wave0_immutable"),
        ("project_roles", "readonly_roles", "freeze_membership"),
        ("task_revisions", "freeze_revision", "wave0_immutable"),
    ):
        require(fn + "()" in triggers[table, name])
    require(
        "BEFORE DELETE OR UPDATE" in triggers["control_audit", "append_only"]
        or "BEFORE UPDATE OR DELETE" in triggers["control_audit", "append_only"]
    )
    require("BEFORE UPDATE ON" in triggers["project_roles", "readonly_roles"])
    if revision in ("0008", "0009"):
        require(
            "freeze_browser_selection"
            in triggers["task_revisions", "freeze_browser_selection"]
        )
        require("ot196_review" in triggers["artifacts", "readonly_review"])
        require(
            any(
                t == "project_roles" and i == "one_role_196" and "UNIQUE" in definition
                for t, i, definition, *_ in meta["indexes"]
            )
        )
    seq = PrivateDict()
    for name, *_ in meta["sequences"]:
        require(re.fullmatch(r"[a-zA-Z0-9_]+", name))
        seq[name] = tuple(
            db.exec_driver_sql(f'SELECT last_value,is_called FROM "{name}"').one()
        )
    meta["positions"] = seq
    meta["privileges"] = [tuple(row) for row in db.exec_driver_sql(ACL)]
    require(set(meta["privileges"]) == expected(tables, seq, revision != "0005", onboarding))
    return meta, sorted(tables)


def audit(db, revision):
    require(revision in ("0005", "0008", "0009") and version(db) == revision)
    width(db, 64 if revision == "0005" else 240)
    roles(db, revision != "0005", revision == "0009")
    meta, tables = objects(db, revision)
    consistent(db)
    # Compare every row, including audit, authorization and queue contents, without
    # emitting values, identifiers or digests to the operator.
    counts = {}
    digest = hashlib.sha256(json.dumps(meta, default=str).encode())
    for name in tables:
        counts[name] = 0
        digest.update(name.encode())
        for row in db.exec_driver_sql(
            f'SELECT row_to_json(t)::text AS r FROM "{name}" t ORDER BY r'
        ):
            counts[name] += 1
            digest.update(row[0].encode() + b"\x00")
    return PrivateDict(counts=counts, revision=revision, digest=digest.hexdigest())
