"""Each durable step is serialized against owner decisions and revocation."""

import json
import os
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select, text, update

from orchestrail_v2.persistence import models as m

from . import lab
from .control import check_halt, halts, event, expired, fingerprint, gate, owner_access, uid
from .errors import fail
from .tasks import repos
from .test_activity import test_step

NODE = os.getenv("ORCHESTRAIL_NODE", "runner-sh-02")
CAPS = set(lab.FILES) | {"browser", "snapshot"}


def heartbeat(factory):
    with factory.begin() as db:
        db.merge(m.Node(id=NODE, heartbeat=m.utcnow(), capabilities=sorted(CAPS)))


def online(db, r):
    n = db.get(m.Node, r.node_id)
    return n and not expired(n.heartbeat + timedelta(seconds=90)) and CAPS.issubset(n.capabilities)


def bind(db, t, r, c, p):
    keys = c.payload_json["confirmed_repos"]
    if (
        not keys
        or not set(keys) <= lab.FILES.keys()
        or any(a.get("node") != NODE for a in json.loads(p.repos_json) if a["repo_key"] in keys)
    ):
        return False
    if db.get(m.Execution, r.id):
        return True
    r.node_id = NODE
    if not online(db, r):
        r.node_id = "CONTROL_ONLY"
        return False
    r.workflow_exec_id = c.command_key
    x = m.Execution(
        run_id=r.id,
        phase="DEVELOP",
        data=dict(
            keys=keys,
            baselines=c.payload_json["repo_baselines"],
            reports=[],
            reviews=[],
            commits={},
            manual={},
            heads={},
        ),
    )
    db.add(x)
    if drift(r, x.data, p):
        baseline_block(db, t, r, x, p, "DEVELOP")
        return True
    t.stage_label = "DEVELOP"
    event(db, t, "执行节点已绑定")
    return True


def actions(x):
    if x.phase == "WAITING_ACCEPTANCE":
        return ["NEXT_REVISION_DRAFT", "ACCEPT_PASS", "REJECT_RETURN", "ABANDON_ACCEPTANCE"]
    if x.phase in ("DELIVERING", "CANCELLING", "STOP_UNKNOWN", "CANCELLED", "SIMULATED"):
        return []
    if x.phase in ("OWNER_HANDOVER", "HANDOVER_CONFLICT"):
        return ["HANDOVER_RETURN"]
    choices = ["CANCEL"]
    if x.phase in ("TEST", "FIX", "REVIEW", "DEVELOP", "PREFLIGHT"):
        choices.append("PAUSE")
    if x.phase in (
        "TEST",
        "FIX",
        "REVIEW",
        "PREFLIGHT",
        "CHANGES_REQUESTED",
        "FIX_ROUNDS_EXHAUSTED",
        "ENV_INTERRUPTED",
        "EVIDENCE_INCOMPLETE",
        "UNRESOLVED_FAILURE",
        "CHECKS_BLOCKED",
    ):
        choices.append("HANDOVER_REQUEST")
    return choices + {
        "PAUSED": ["RESUME"],
        "WRITE_GRANT_MISSING": ["GRANT"],
        "PREFLIGHT": ["DELIVERY_PREFLIGHT"],
        "IMPACT_PENDING": ["RESOLVE_IMPACT"],
        "CHANGES_REQUESTED": ["OBJECT"],
        "ENV_INTERRUPTED": ["RETRY"],
        "EVIDENCE_INCOMPLETE": ["RETRY"],
    }.get(x.phase, [])


def drift(r, d, p):
    return repos(p) != d["baselines"] or any(
        lab.git(lab.tree(r.id, k), "rev-parse", "main") != head for k, head in d["heads"].items()
    )


def baseline_block(db, t, r, x, p, resume):
    old = x.data["baselines"]
    new = repos(p)
    item = dict(
        id=uid(),
        kind="BASELINE_CHANGED",
        todo_version=1,
        assessment="目标变化，影响未知，请核对后确认或重新规划",
        old=old,
        new=new,
        new_heads={k: lab.git(lab.tree(r.id, k), "rev-parse", "main") for k in x.data["heads"]},
    )
    transition(db, t, x, "IMPACT_PENDING", impact=item, resume=resume)


def rights(p, t, field):
    return set((p.admission or {}).get(field, {}).get(t.owner_user_id, []))


def writable(db, t, p, x, keys):
    grants = db.scalars(
        select(m.RepoWriteGrantRow)
        .filter_by(
            task_id=t.id, revision_id=t.current_revision_id, revoked_at=None, grant_scope="WRITE"
        )
        .with_for_update(read=True)
    )
    available = {g.repo_key for g in grants if not expired(g.expires_at) and expired(g.granted_at)}
    return set(keys) <= (
        available & set(x.data["keys"]) & rights(p, t, "write") & repos(p).keys() & lab.FILES.keys()
    )


def transition(db, t, x, phase, **fields):
    if phase == "IMPACT_PENDING":
        from .projections import KINDS

        item = fields["impact"]
        db.add(
            m.DecisionRow(
                id=item["id"],
                org_id=t.org_id,
                task_id=t.id,
                revision_id=t.current_revision_id,
                run_id=t.active_run_id,
                owner_user_id=t.owner_user_id,
                decision_type=KINDS[item["kind"]],
                target_ref=item.get("repo_key") or item["id"],
                binding_hash=fingerprint(item),
                title="请核对变更影响并选择做法",
                todo_version=item["todo_version"],
            )
        )
    x.phase = t.stage_label = phase
    x.data = {**x.data, **fields}
    event(db, t, phase)


def guard(db, t, p, r, x, token, key):
    db.refresh(r, with_for_update=True)
    if (
        r.attempt_fence_token != token
        or r.status != "RUNNING"
        or r.id != t.active_run_id
        or r.node_id != NODE
        or not online(db, r)
        or x.phase not in ("DEVELOP", "FIX", "RETURNING")
    ):
        fail(409, "AGENT_STOP_PENDING")
    owner_access(db, dict(id=t.owner_user_id, org_id=t.org_id), t)
    check_halt(db, p)
    if not writable(db, t, p, x, [key]):
        fail(422, "WRITE_GRANT_MISSING")


def implement(db, t, p, r, x, v, token):
    d = x.data
    fixing = x.phase == "FIX"
    commits, heads = dict(d["commits"]), dict(d["heads"])
    ledger = None
    for key in d["keys"]:
        guard(db, t, p, r, x, token, key)
        git = db.info.get("pilot")
        if getattr(git, "live", False) and v.delivery_mode == "REAL":
            if p.id != "mall-core":
                fail(422, "REAL_DELIVERY_NOT_ENABLED")
            path = git.prepare(r.id, key, t.owner_user_id)
        else:
            path = lab.prepare(r.id, key, key in (p.admission or {}).get("already_paid", []))
        if fixing and d.get("repair_heads"):
            head = d["repair_heads"][key]
            if head != heads[key]:
                lab.git(path, "update-ref", "refs/heads/main", head, heads[key])
                heads[key] = head
        heads.setdefault(key, lab.git(path, "rev-parse", "main"))
        file = path / lab.FILES[key]
        if x.phase != "RETURNING" and (fixing or key not in commits):
            data = (lab.TEMPLATE / key / file.name).read_bytes().replace(b"pending", b"paid")
            if fixing:
                # Keep unrelated manual edits intact. An unrecognised shape needs a human.
                import re

                current = file.read_bytes()
                if key == "shop-web":
                    data = re.sub(
                        rb"<output>[^<]*</output>", b"<output>paid</output>", current, count=1
                    )
                else:
                    data = re.sub(rb'("status"\s*:\s*)"[^"]*"', rb'\1"paid"', current, count=1)
            if fixing and d.get("repair_heads") and data == file.read_bytes():
                # Local acceptance fixture: expose the missing page while keeping page one intact.
                page = d["generation"]
                if key == "order-api":
                    order = json.loads(data)
                    order[f"page_{page}"] = {"status": "paid"}
                    data = (json.dumps(order) + "\n").encode()
                else:
                    data += f'<section data-page="{page}">paid</section>'.encode()
            if file.read_bytes() != data:
                guard(db, t, p, r, x, token, key)
                if fixing and not ledger:
                    if v.fix_rounds_used >= 3:
                        fail(422, "FIX_ROUNDS_EXHAUSTED")
                    v.fix_rounds_used += 1
                    ledger = m.FixRoundRow(
                        id=uid(),
                        revision_id=v.id,
                        run_id=r.id,
                        round_no=v.fix_rounds_used,
                        trigger_source="FUNCTIONAL_FAILURE",
                        first_write_at=m.utcnow(),
                        repos_touched_json=[],
                    )
                    db.add(ledger)
                if ledger:
                    ledger.repos_touched_json = [*ledger.repos_touched_json, key]
                    db.flush()
                file.write_bytes(data)
        guard(db, t, p, r, x, token, key)
        commits[key] = lab.commit(path)
    if fixing and not ledger:
        return transition(db, t, x, "UNRESOLVED_FAILURE")
    transition(
        db,
        t,
        x,
        "TEST",
        commits=commits,
        heads=heads,
        repair_heads=None,
        charged=bool(ledger),
        retry=0,
        recap=0,
    )


def files(run, commits):
    # A single-repo task gets an immutable integration fixture, never a sibling checkout.
    content = {
        "/api/order" if k == "order-api" else "/": lab.git(
            lab.tree(run, k), "show", commits[k] + ":" + name
        ).encode()
        if k in commits
        else (lab.TEMPLATE / k / name).read_bytes().strip().replace(b"pending", b"paid")
        for k, name in lab.FILES.items()
    }
    if b'"page_' in content["/api/order"]:
        order = json.loads(content["/api/order"])
        for n in range(2, 5):
            if f"page_{n}" in order:
                content[f"/api/order/{n}"] = json.dumps(order.pop(f"page_{n}")).encode()
        content["/api/order"] = json.dumps(order).encode()
    return content


def optional_checks(pack, content):
    api = json.loads(content["/api/order"])
    page = content["/"].decode()
    checks = {
        "contract_check": api.get("status") == "paid" and "<output>paid</output>" in page,
        "lint": "<script" not in page.lower() and "<<<<<<<" not in page,
        "unit_test": api == {"status": "paid"},
    }
    return {
        key: "PASS" if checks.get(key) else "FAILED"
        for key, on in pack.optional_checks_json.items()
        if on
    }


def independent_review(plan, cases, diffs, report, manual, objections):
    # Pure reviewer receives no workspace handle or command runner.
    issues = [
        dict(
            id=key,
            issue_id=key,
            repo_key=key,
            severity="BLOCKING",
            title="需核对额外改动",
            detail="发现未完成标记或新增文件",
            status="OPEN",
        )
        for key, diff in diffs.items()
        if "TODO" in diff or "FIXME" in diff or "new file mode" in diff
    ]
    covered = set(diffs) == set(report["tested_commits_map"]) and set(manual) <= set(diffs)
    return dict(
        review_id=uid(),
        reviewer_profile="INDEPENDENT_REVIEWER",
        reviewer_identity="readonly:" + uid(),
        reviewed_commits_map=report["tested_commits_map"],
        covers_manual_changes=covered,
        verdict="CHANGES_REQUESTED" if issues else "PASS" if covered else "INCOMPLETE",
        blocking_issues=issues,
        advisory_notes=[],
        objections=[dict(item, status="UPHELD" if issues else "OVERTURNED") for item in objections],
        refs=[plan, cases, fingerprint(diffs), fingerprint(report), fingerprint(manual)],
    )


def release_run(db, t, r, x, proof):
    r.status = "CANCELLED"
    r.safe_stop_evidence_ref = proof
    t.active_run_id = None
    db.execute(
        update(m.DecisionRow).filter_by(run_id=r.id, status="OPEN").values(status="SUPERSEDED")
    )
    db.execute(update(m.TestServiceLeaseRow).filter_by(run_id=r.id).values(status="STOPPED"))
    transition(db, t, x, "CANCELLED")


def step(factory, run_id, expected=None):
    with factory.begin() as db:
        if db.bind.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        row = db.execute(
            select(m.TaskRow.org_id, m.TaskRow.project_id, m.TaskRow.id).filter_by(
                active_run_id=run_id
            )
        ).first()
        if not row:
            return
        gate(db, row.org_id)
        p = db.get(m.ProjectRow, row.project_id, with_for_update={"read": True})
        t = db.get(m.TaskRow, row.id, with_for_update=True)
        r = db.get(m.TaskRunRow, run_id, with_for_update=True)
        x = db.get(m.Execution, run_id)
        if (
            not x
            or t.active_run_id != run_id
            or (expected is not None and expected != t.state_version)
            or r.node_id != NODE
            or not online(db, r)
        ):
            return
        d = x.data
        v = db.get(m.TaskRevisionRow, r.revision_id)
        if x.phase == "CANCELLING":
            return release_run(db, t, r, x, "node:" + NODE)
        if x.phase == "STOPPING_AGENT_FOR_HANDOVER":
            owner_access(db, dict(id=t.owner_user_id, org_id=t.org_id), t)
            if (
                not lab.matches(r.id, d["commits"])
                or halts(db, p)
                or t.review_required
                or not writable(db, t, p, x, d["requested"])
            ):
                return
            return transition(
                db,
                t,
                x,
                "OWNER_HANDOVER",
                base_diff_hash=fingerprint(d["commits"]),
                stopped_at=m.utcnow().isoformat(),
            )
        if (
            r.status != "RUNNING"
            or x.phase not in ("DEVELOP", "TEST", "FIX", "REVIEW", "RETURNING")
            or t.review_required
        ):
            return
        if db.scalar(select(m.DecisionRow.id).filter_by(run_id=r.id, status="OPEN")):
            return
        check_halt(db, p)
        owner_access(db, dict(id=t.owner_user_id, org_id=t.org_id), t)
        if (
            p.readiness_status != "READY"
            or (p.admission or {}).get("read_allowed", True) is not True
        ):
            return
        if not writable(db, t, p, x, d["keys"]):
            return transition(db, t, x, "WRITE_GRANT_MISSING", resume=x.phase)
        if x.phase == "RETURNING" and lab.workspace_hash(r.id, d["keys"]) != d["returned_hash"]:
            return transition(db, t, x, "HANDOVER_CONFLICT", conflict_files=list(d["keys"]))
        if x.phase != "RETURNING" and d["commits"] and not lab.matches(r.id, d["commits"]):
            return transition(db, t, x, "WORKSPACE_DRIFT")
        if drift(r, d, p):
            return baseline_block(db, t, r, x, p, x.phase)
        if x.phase in ("DEVELOP", "FIX", "RETURNING"):
            return implement(db, t, p, r, x, v, r.attempt_fence_token)
        if x.phase == "TEST":
            return test_step(db, t, r, x, v)
        plan = db.get(m.PlanVersionRow, r.approved_plan_id)
        diffs = {
            k: lab.git(lab.tree(r.id, k), "diff", "--no-ext-diff", "--binary", d["heads"][k], sha)
            for k, sha in d["commits"].items()
        }
        review = independent_review(
            plan.plan_artifact_ref,
            plan.testcase_artifact_ref,
            diffs,
            d["reports"][-1],
            d["manual"],
            d.get("objections", []),
        )
        checks = optional_checks(
            db.get(m.PolicyPackRow, v.pinned_policy_release_id), files(r.id, d["commits"])
        )
        phase = "PREFLIGHT" if review["verdict"] == "PASS" else "CHANGES_REQUESTED"
        if any(value != "PASS" for value in checks.values()):
            phase = "CHECKS_BLOCKED"
        transition(
            db, t, x, phase, reviews=[*d["reviews"], review], objections=[], optional_checks=checks
        )
        if phase == "PREFLIGHT":
            from .simulation import approve_ready

            approve_ready(db, t, p, r, x)


def pending(factory):
    heartbeat(factory)
    with factory.begin() as db:
        from .evidence import purge_replaced

        from .lifecycle import maintenance

        maintenance(db)
        purge_replaced(db)
        lease = m.TestServiceLeaseRow
        db.execute(
            update(lease)
            .where(lease.status == "READY", lease.expires_at <= m.utcnow())
            .values(status="STOPPED_EXPIRED")
        )
        commands = db.scalars(select(m.OutboxRow.id).filter_by(dispatch_status="PENDING")).all()
        runs = db.execute(
            select(m.TaskRow.active_run_id, m.TaskRow.state_version)
            .join(m.TaskRunRow, m.TaskRunRow.id == m.TaskRow.active_run_id)
            .join(m.Execution, m.Execution.run_id == m.TaskRunRow.id)
            .where(m.TaskRunRow.node_id == NODE, m.TaskRunRow.status.in_(["RUNNING", "CANCELLING"]))
        ).all()
        return [dict(command=c) for c in commands] + [dict(run_id=r, expected=v) for r, v in runs]


def advance(factory, item):
    from .outbox import dispatch, LOCAL

    try:
        if "command" in item:
            dispatch(factory, item["command"], LOCAL)
        else:
            step(factory, **item)
    except HTTPException as exc:
        if exc.status_code not in (403, 422):
            raise


def tick(factory):
    for item in pending(factory):
        advance(factory, item)
