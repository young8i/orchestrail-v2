"""Each durable step is serialized against owner decisions and revocation."""

import json
import os
from ..node import registry
from ..workspace import changes, planning, registry as projects
from ..node.local import pending as pending

from fastapi import HTTPException
from sqlalchemy import select, text, update

from orchestrail_v2.persistence import models as m

from . import lab
from .control import (
    check_halt,
    halts,
    event,
    expired,
    fingerprint,
    gate,
    owner_access,
    uid,
)
from .errors import fail
from .tasks import repos
from .test_activity import test_step

NODE = os.getenv("ORCHESTRAIL_NODE", "runner-sh-02")
CAPS = {"browser", "snapshot"}


def heartbeat(factory):
    with factory.begin() as db:
        row = db.get(m.Node, NODE, with_for_update=True)
        if not row or not row.org_id:
            db.merge(m.Node(id=NODE, heartbeat=m.utcnow(), capabilities=sorted(CAPS)))


def online(db, r):
    return registry.live(db, r)


def bind(db, t, r, c, p):
    keys = c.payload_json["confirmed_repos"]
    if (
        not keys
        or not set(keys) <= repos(p).keys()
        or registry.project_node(p) != NODE
    ):
        return False
    if db.get(m.Execution, r.id):
        return True
    if r.node_id not in (NODE, "CONTROL_ONLY"):
        return False
    old, r.node_id = r.node_id, NODE
    if not online(db, r):
        r.node_id = old
        return False
    t.execution_node_id = db.get(m.TaskRevisionRow, r.revision_id).execution_node_id = NODE
    if r.dispatch_mode == "LOCAL_TICK":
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
            **planning.scope(p, r, keys),
        ),
    )
    from .drill190 import scope

    drill = scope(db.info.get("pilot"))
    if drill:
        drill.check(t, r, keys)
        x.data["drill_target"] = drill.target
    db.add(x)
    if drift(r, x.data, p):
        baseline_block(db, t, r, x, p, "DEVELOP")
        return True
    t.stage_label = "DEVELOP"
    event(db, t, "执行节点已绑定")
    return True


def actions(x):
    if x.phase == "ENV_INTERRUPTED" and x.data.get("browser_blocked"):
        return ["CANCEL"] if x.data.get("handle_lost") else ["RETRY", "CANCEL"]
    if x.phase == "WAITING_ACCEPTANCE":
        return [
            "NEXT_REVISION_DRAFT",
            "ACCEPT_PASS",
            "REJECT_RETURN",
            "ABANDON_ACCEPTANCE",
        ]
    if x.phase in (
        "DELIVERING",
        "CANCELLING",
        "STOP_UNKNOWN",
        "CANCELLED",
        "SIMULATED",
    ):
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


def tracking(data, key=None):
    from .drill190 import TARGETS

    name = data.get("drill_target")
    if "drill_target" in data and name not in TARGETS:
        fail(409, "APPROVAL_BINDING_INVALIDATED")
    if name:
        return name
    targets = data.get("target_branches") or {}
    if key in targets:
        return targets[key]
    if len(set(targets.values())) == 1:
        return next(iter(targets.values()))
    if data.get("real_git"):
        fail(409, "APPROVAL_BINDING_INVALIDATED")
    return lab.TEMPLATE_BRANCH


def branch_ref(data, key):
    target = tracking(data, key)
    return "refs/heads/" + target if data.get("real_git") else target


def drift(r, d, p):
    if d.get("real_git") and (
        d["registry_binding"] != projects.binding(p)
        or not lab.matches(r.id, d["integration_heads"])
    ):
        return True
    return repos(p) != d["baselines"] or any(
        lab.git(lab.tree(r.id, k), "rev-parse", branch_ref(d, k)) != head
        for k, head in d["heads"].items()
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
        new_heads={
            k: lab.git(lab.tree(r.id, k), "rev-parse", branch_ref(x.data, k)) for k in x.data["heads"]
        },
    )
    transition(db, t, x, "IMPACT_PENDING", impact=item, resume=resume)


def rights(p, t, field):
    return set((p.admission or {}).get(field, {}).get(t.owner_user_id, []))


def writable(db, t, p, x, keys):
    grants = db.scalars(
        select(m.RepoWriteGrantRow)
        .filter_by(
            task_id=t.id,
            revision_id=t.current_revision_id,
            revoked_at=None,
            grant_scope="WRITE",
        )
        .with_for_update(read=True)
    )
    available = {g.repo_key for g in grants if not expired(g.expires_at) and expired(g.granted_at)}
    return set(keys) <= (
        available & set(x.data["keys"]) & rights(p, t, "write") & repos(p).keys()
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
    if key not in x.data["keys"] or not writable(db, t, p, x, x.data["keys"]):
        fail(422, "WRITE_GRANT_MISSING")


def implement(db, t, p, r, x, v, token, patches, *, usage=None):
    d = x.data
    source = x.phase
    fixing = x.phase == "FIX"
    commits, heads = dict(d["commits"]), dict(d["heads"])
    ledger = None

    def charge(key):
        nonlocal ledger
        if not fixing:
            return
        if not ledger:
            if v.fix_rounds_used >= v.fix_rounds_limit:
                fail(422, "FIX_ROUNDS_EXHAUSTED")
            v.fix_rounds_used += 1
            ledger = m.FixRoundRow(
                id=uid(), revision_id=v.id, run_id=r.id, round_no=v.fix_rounds_used,
                trigger_source="FUNCTIONAL_FAILURE", first_write_at=m.utcnow(), repos_touched_json=[],
            )
            db.add(ledger)
        if key not in ledger.repos_touched_json:
            ledger.repos_touched_json = [*ledger.repos_touched_json, key]
            db.flush()

    if d.get("real_git"):
        if fixing and v.fix_rounds_used >= v.fix_rounds_limit:
            fail(422, "FIX_ROUNDS_EXHAUSTED")
        commits = changes.apply(
            r.id, d["keys"], patches, lambda k: guard(db, t, p, r, x, token, k),
            charge, manual=x.phase == "RETURNING",
        )
    for key in ([] if d.get("real_git") else d["keys"]):
        guard(db, t, p, r, x, token, key)
        path = lab.tree(r.id, key)
        if fixing and d.get("repair_heads"):
            head = d["repair_heads"][key]
            if head != heads[key]:
                lab.git(path, "update-ref", "refs/heads/" + tracking(d), head, heads[key])
                heads[key] = head
        heads.setdefault(key, lab.git(path, "rev-parse", tracking(d)))
        file = path / lab.FILES[key]
        if key in patches:
            data = patches[key].encode()
            if file.read_bytes() != data:
                guard(db, t, p, r, x, token, key)
                charge(key)
                guard(db, t, p, r, x, token, key)
                if (
                    lab.tree(r.id, key) != path
                    or file.stat().st_nlink != 1
                    or lab.git(path, "remote")
                ):
                    fail(409, "AI_FENCE_REJECTED")
                lab.write_proposal(path, key, data)
        guard(db, t, p, r, x, token, key)
        if lab.tree(r.id, key) != path or lab.git(path, "remote"):
            fail(409, "AI_FENCE_REJECTED")
        commits[key] = lab.commit(path)
    for key in d["keys"]:
        guard(db, t, p, r, x, token, key)
    if fixing and not ledger:
        return transition(db, t, x, "UNRESOLVED_FAILURE")
    transition(
        db,
        t,
        x,
        "TEST",
        commits=commits,
        heads=heads,
        manual_ranges=[
            *d.get("manual_ranges", []),
            *(
                [
                    dict(repo_key=k, base=d["commits"][k], head=sha)
                    for k, sha in commits.items()
                    if sha != d["commits"][k]
                ]
                if x.phase == "RETURNING"
                else []
            ),
        ],
        repair_heads=None,
        pending_commands=[],
        charged=bool(ledger),
        retry=0,
        recap=0,
    )
    if db.info.get("scope"):
        from ..workspace import provenance

        provenance.record(db, t, p, r, x, source, usage=usage, patches=patches)


def files(run, commits):
    if (lab.root() / "runs" / run).is_dir():
        # Real projects use a command service. Never expose source files as preview bytes.
        return {}
    # Only the offline demo has an immutable integration fixture.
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
    if not content:
        return {}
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


def release_run(db, t, r, x, proof):
    r.status = "CANCELLED"
    r.safe_stop_evidence_ref = proof
    t.active_run_id = None
    db.execute(
        update(m.DecisionRow).filter_by(run_id=r.id, status="OPEN").values(status="SUPERSEDED")
    )
    db.execute(update(m.TestServiceLeaseRow).filter_by(run_id=r.id).values(status="STOPPED"))
    if x:
        transition(db, t, x, "CANCELLED")
    else:
        t.stage_label = "CANCELLED"
        event(db, t, "取消完成")


def step(factory, run_id, expected=None, *, temporal=False):
    from ..ai.runtime import execute

    return execute(factory, _step(factory, run_id, expected, temporal))


def _step(factory, run_id, expected, temporal):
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
            or (r.dispatch_mode == "TEMPORAL") != temporal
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
        if r.last_browser_error or r.last_node_error:
            return
        if scope := db.info.get("scope"):
            from ..workspace.staging import verify

            if scope.role != "node" or not scope.matches(t, p, r, v):
                return
            try:
                verify(t, p, r, d.get("commits"), check_tree=x.phase != "RETURNING",
                       db=db, execution=x)
            except HTTPException:
                from ..node.state import error
                r.last_node_error = error("REAL_REPO_MIRROR_UNAVAILABLE",
                                          reason="INVALID_HANDOFF", node_id=r.node_id)
                return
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
        if x.phase == "RETURNING":
            from .ai_steps import rollback_tree

            backup = changes.rollback(r.id, d["keys"], manual=True) if d.get("real_git") else rollback_tree(r.id, d["keys"])
            with backup:
                return implement(db, t, p, r, x, v, r.attempt_fence_token, [])
        if x.phase == "TEST":
            result = test_step(db, t, r, x, v)
            if scope:
                from ..workspace import provenance

                provenance.record(db, t, p, r, x, "TEST")
            return result
        from .ai_steps import prepare

        return prepare(db, t, p, r, x, v)


def finish_review(db, t, p, r, x, v, review, *, usage=None):
    d = x.data
    pack = db.get(m.PolicyPackRow, v.pinned_policy_release_id)
    if d.get("real_git"):
        steps = d["reports"][-1]["command_steps"]
        checks = {
            k: "PASS" if any(s["slot"] == k and s["status"] == "PASS" for s in steps) else "FAILED"
            for k, enabled in pack.optional_checks_json.items() if enabled
        }
    else:
        checks = optional_checks(pack, files(r.id, d["commits"]))
    phase = "PREFLIGHT" if review["verdict"] == "PASS" else "CHANGES_REQUESTED"
    if any(value != "PASS" for value in checks.values()):
        phase = "CHECKS_BLOCKED"
    transition(
        db,
        t,
        x,
        phase,
        reviews=[*d["reviews"], review],
        objections=[],
        optional_checks=checks,
    )
    if db.info.get("scope"):
        from ..workspace import provenance

        provenance.record(db, t, p, r, x, "REVIEW", usage=usage)
    if phase == "PREFLIGHT":
        from .simulation import approve_ready

        approve_ready(db, t, p, r, x)


def advance(factory, item):
    from .outbox import dispatch, LOCAL
    from . import drill190

    drill = drill190.isolated(factory)
    if drill and item not in drill190.pending(factory, drill):
        return

    try:
        if "command" in item:
            dispatch(factory, item["command"], LOCAL)
        else:
            step(factory, **item)
    except HTTPException as exc:
        from ..ai.errors import STATUS

        if exc.status_code not in (403, 422) and not (
            isinstance(exc.detail, dict) and exc.detail.get("code") in STATUS
        ):
            raise


def tick(factory):
    for item in pending(factory):
        advance(factory, item)
