"""The durable IN_FLIGHT commit is the stop/write serialization point."""

from threading import Lock
import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from orchestrail_v2.persistence import models as m
from . import engine as e, inputs as i, pilot_types as types, ledger as l
from .control import WRITE, Tx, event, state, uid
from .errors import fail
from .pilot import candidates, remote, require_access, iso
from .plans import invalid
from ..infra.gitlab import GenericGitLabAdapter
from ..delivery.builtin_gitlab import TransportViolation

execute_locks = [Lock() for _ in range(64)]
router = APIRouter(prefix="/v2/tasks/{task_id}/deliveries", responses=WRITE)


def result(w, d, **kw):
    return dict(delivery_id=d.id, state_version=w.task.state_version, operation_id=w.key, **kw)


def end_step(w, d, a):
    db, t = w.db, w.task
    if all(row.repo_status in l.DONE for row in l.rows(db, d)):
        from .acceptance import activate

        activate(w, d)
    else:
        d.status = "PARTIAL_READY_FOR_DECISION"
        event(db, t, "等待补交或终止")
    l.notify(db, t, d, a)


def execute_one(w, d, a, b, kind):
    db, t = w.db, w.task
    git = remote(w)
    l.guard(w, d, b, a, kind)
    req = l.request(git, d, a)
    key = req.effect_keys.push_key if kind == "PUSH" else req.effect_keys.mr_key
    at = l.attempt(db, a, kind)
    if at:
        if at.effect_key != key or at.attempt_status != "CONFIRMED_NOT_APPLIED":
            invalid()
    else:
        at = m.DeliveryAttemptRow(id=uid(), delivery_repo_id=a.id, effect_type=kind, effect_key=key)
        db.add(at)
    command = m.OutboxRow(
        id=uid(),
        task_id=t.id,
        run_id=d.run_id,
        command_type="PILOT_" + kind,
        command_key="pilot:" + uid(),
        dispatch_status="DISPATCHING",
        payload_json=dict(
            revision_id=t.current_revision_id,
            effect_key=key,
            attempt_id=at.id,
            decision_id=d.decision_id,
            operation_id=w.key,
        ),
    )
    db.add(command)
    prior = a.repo_status
    a.repo_status = at.attempt_status = "IN_FLIGHT"
    d.status = "IN_PROGRESS"
    l.notify(db, t, d, a)
    task_id = t.id
    db.commit()
    db.expire_all()
    w.authorize("execute", task_id, None, None)
    if at.attempt_status != "IN_FLIGHT" or a.repo_status != "IN_FLIGHT":
        invalid()
    try:
        l.guard(w, d, b, a, kind)
        state(t, b.expected_state_version)
    except HTTPException:
        at.attempt_status = "CONFIRMED_NOT_APPLIED"
        command.dispatch_status = "CANCELLED"
        a.repo_status = prior
        d.status = "PARTIAL_READY_FOR_DECISION"
        l.notify(db, t, d, a)
        raise
    try:
        previous = a.previous_mr_ref if a.action_kind == "UPDATE_MR" else None
        if isinstance(git, GenericGitLabAdapter):
            res = git.perform(req, kind, previous, user=w.actor["id"])
        else:
            res = git.perform(req, kind, previous)
        if res.remote_head_sha != a.tested_commit:
            raise ValueError()
        if kind == "PUSH":
            at.attempt_status = a.repo_status = "PUSHED"
            l.observe(db, at, a.tested_commit, "PUSHED")
        else:
            items = candidates(git, d.run_id, a.repo_key, req.source_branch)
            if len(items) != 1 or not l.exact(items[0], a) or res.mr_ref != f"!{items[0]['iid']}":
                raise ValueError()
            l.verified(db, a, at, items[0])
        command.dispatch_status = "ACKED"
        command.ack_receipt_json = dict(effect_key=key, status=a.repo_status)
        w.writes += res.real_remote_writes
        d.real_remote_writes += res.real_remote_writes
        l.notify(db, t, d, a)
    except Exception as error:
        command.dispatch_status = "UNKNOWN"
        a.repo_status = "WRITE_UNKNOWN"
        at.attempt_status = "UNKNOWN"
        d.status = "PAUSED_WRITE_UNKNOWN"
        event(db, t, "等待只读对账")
        l.notify(db, t, d, a)
        if isinstance(error, TransportViolation):
            raise
        fail(
            422,
            "DELIVERY_RESULT_UNKNOWN",
            delivery_id=d.id,
            repo_key=a.repo_key,
            effect_key=key,
            current_state_version=t.state_version,
            verified_repos=[v.repo_key for v in l.rows(db, d) if v.repo_status in l.DONE],
            unknown_repos=[a.repo_key],
        )


@router.post("/execute", responses={202: {"model": types.ExecutionResult}})
def execute(task_id: i.Id, body: types.Execute, w: Tx) -> types.ExecutionResult:
    def apply():
        db = w.db
        w.writes = 0
        from ..infra.gitlab import require_delivery
        from .tasks import repos

        require_delivery(w, repos(w.project))
        key = db.scalar(
            select(m.DeliveryRow.id).filter_by(decision_id=body.decision_id, mode="REAL")
        )
        if not key:
            invalid()
        d = l.delivery(w, key)
        l.unlocked(db, d)
        from .drill190 import scope
        from .receipt190 import ReceiptGuard

        git = remote(w)
        drill = scope(git)
        if drill and drill.target == "g3-190-2471-receipt" and (
            not isinstance(git.perform, ReceiptGuard)
            or git.perform.ids != (drill.task, drill.revision, d.id)
        ):
            invalid()
        state(w.task, body.expected_state_version)
        rows = l.rows(db, d)
        if not rows or {a.repo_key for a in rows} != set(d.context["plan"]):
            invalid()
        missing = {a.repo_key for a in rows if a.repo_status not in l.DONE}
        if not missing:
            dec = db.get(m.DecisionRow, body.decision_id)
            if (
                not dec
                or body.preflight_id != dec.target_ref
                or body.binding_hash != d.binding_hash
            ):
                invalid()
            from .pilot import check_time

            check_time(dec)
            from .plans import active

            active(w)
        if (
            body.repo_keys is not None
            and (not body.repo_keys or not set(body.repo_keys) <= missing)
        ) or (d.status != "APPROVED_PENDING_EXEC" and not body.resume_missing_only):
            invalid()
        for a in rows:
            if a.repo_key not in (body.repo_keys or missing):
                continue
            try:
                if a.repo_status != "PUSHED":
                    execute_one(w, d, a, body, "PUSH")
                execute_one(w, d, a, body, "MR")
            except httpx.HTTPError:
                fail(
                    409,
                    "PREVIOUS_MR_STATE_UNKNOWN",
                    repo_key=a.repo_key,
                    candidate_mrs=[],
                )
        end_step(w, d, rows[-1])
        repos = []
        for a in rows:
            repos.append(
                dict(
                    d.context["plan"][a.repo_key],
                    repo_status=a.repo_status,
                    mr_ref=a.mr_ref,
                    mr_url=l.url(d, a, remote(w)),
                    merge_state=a.merge_state,
                    observed_at=l.observed(db, a),
                    real_remote_writes=sum(
                        bool(at and at.attempt_status in ("PUSHED", "MR_VERIFIED"))
                        for at in [l.attempt(db, a, k) for k in ("PUSH", "MR")]
                    ),
                )
            )
        return JSONResponse(
            result(
                w,
                d,
                mode="REAL",
                delivery_status=d.status,
                real_remote_writes=w.writes,
                can_enter_acceptance=d.can_enter_acceptance,
                acceptance_decision_id=d.context.get("acceptance"),
                repositories=repos,
            ),
            200 if d.can_enter_acceptance else 202,
        )

    # Serialize same-key requests across the durable fences in this single-process lab.
    with execute_locks[hash(w.key) % len(execute_locks)]:
        return w.run("execute", body, apply, task_id=task_id)


@router.post("/{delivery_id}/stop")
def stop(task_id: i.Id, delivery_id: i.Id, body: types.StopBody, w: Tx) -> types.Stopped:
    def apply():
        db, t = w.db, w.task
        d = l.delivery(w, delivery_id, False)
        state(t, body.expected_state_version)
        started = [a.repo_key for a in l.rows(db, d) if l.attempt(db, a, "PUSH")]
        if started:
            if d.status != "ALL_VERIFIED":
                d.context = dict(d.context, frozen=True, stop_reason=body.reason)
                event(db, t, "停止后续写入")
            return JSONResponse(
                {
                    "error": dict(
                        code="STOP_REQUIRES_RECONCILIATION",
                        message="请核对已发出的写入",
                        retryable=False,
                        operation_id=w.key,
                        details=dict(
                            delivery_id=d.id,
                            in_flight_or_written_repos=started,
                            current_state_version=t.state_version,
                        ),
                    )
                },
                409,
            )
        l.delivery(w, d.id)
        d.status = "STOPPED_BEFORE_WRITE"
        d.context = dict(d.context, stop_reason=body.reason)
        db.get(m.DecisionRow, d.decision_id).status = "INVALIDATED"
        e.transition(db, t, db.get(m.Execution, d.run_id), "PREFLIGHT", reused=True)
        return result(w, d, status=d.status, real_remote_writes=0)

    return w.run("stop", body, apply, task_id=task_id)


@router.post("/{delivery_id}/repos/{repo_key}/reconcile")
def reconcile(
    task_id: i.Id, delivery_id: i.Id, repo_key: i.Id, body: i.Expected, w: Tx
) -> types.Reconciled:
    def apply():
        db = w.db
        d = l.delivery(w, delivery_id)
        state(w.task, body.expected_state_version)
        a = next((a for a in l.rows(db, d) if a.repo_key == repo_key), None)
        if not a:
            fail(404)
        if a.repo_status not in l.UNKNOWN:
            invalid()
        git = remote(w)
        req = l.request(git, d, a)
        at = l.attempt(db, a, "MR") or l.attempt(db, a, "PUSH")
        from .drill190 import scope

        if scope(git) or isinstance(git, GenericGitLabAdapter):
            if isinstance(git, GenericGitLabAdapter):
                from ..infra.gitlab import require_delivery

                require_delivery(w, d.context["plan"])
            elif getattr(git, "live", False):
                git.credentials(repo_key, w.actor["id"])
            if not at or at.effect_key != (
                req.effect_keys.mr_key if at.effect_type == "MR" else req.effect_keys.push_key
            ):
                invalid()
            if git.head(d.run_id, repo_key, a.target_branch) != a.target_head:
                invalid()
        outcome = "UNKNOWN_BLOCKED"
        head = None
        try:
            require_access(w, [repo_key])
            head = git.head(d.run_id, repo_key, req.source_branch)
            items = candidates(git, d.run_id, repo_key, req.source_branch)
            if (
                head == a.tested_commit
                and len(items) == 1
                and l.exact(items[0], a)
                and (not scope(git) or items[0]["iid"] > 1)
                and (
                    not getattr(git, "live", False)
                    or (
                        at.effect_type == "MR"
                        and items[0].get("description") == req.mr_description
                        and items[0].get("title") == req.mr_title
                    )
                )
                and (
                    not a.previous_mr_ref
                    or a.action_kind != "UPDATE_MR"
                    or a.previous_mr_ref == f"!{items[0]['iid']}"
                )
            ):
                l.verified(db, a, at, items[0])
                outcome = "MR_VERIFIED"
                d.real_remote_writes += 1
            elif (
                (
                    not getattr(git, "live", False)
                    or (at.effect_type == "PUSH" and head == a.tested_commit)
                )
                and not items
                and head in (None, a.tested_commit)
                and (head or at.effect_type == "PUSH")
            ):
                outcome = "CONFIRMED_NOT_APPLIED"
                at.attempt_status = outcome
                a.repo_status = "PUSHED" if head else "PENDING"
                if head and at.effect_type == "PUSH":
                    at.attempt_status = "PUSHED"
                    d.real_remote_writes += 1
        except TransportViolation:
            raise
        except (httpx.HTTPError, HTTPException, ValueError, OSError, KeyError):
            pass
        if outcome == "UNKNOWN_BLOCKED":
            a.repo_status = "WRITE_UNKNOWN"
            d.status = "PAUSED_WRITE_UNKNOWN"
            at.attempt_status = "UNKNOWN"
            l.notify(db, w.task, d, a)
        else:
            for command in db.scalars(
                select(m.OutboxRow)
                .filter_by(run_id=d.run_id)
                .where(m.OutboxRow.dispatch_status.in_(["UNKNOWN", "DISPATCHING"]))
            ):
                if command.payload_json.get("attempt_id") == at.id:
                    command.dispatch_status = "RECONCILED"
                    command.ack_receipt_json = dict(outcome=outcome)
            end_step(w, d, a)
        l.observe(db, at, head, outcome)
        return result(
            w,
            d,
            repo_key=repo_key,
            reconcile_outcome=outcome,
            repo_status=a.repo_status,
            mr_ref=a.mr_ref,
            mr_url=l.url(d, a, remote(w)),
            remote_head_sha=head,
            observed_at=iso(m.utcnow()),
            real_remote_writes=0,
            can_enter_acceptance=d.can_enter_acceptance,
        )

    return w.run("reconcile", body, apply, task_id=task_id)


@router.post("/{delivery_id}/terminate-partial")
def terminate(task_id: i.Id, delivery_id: i.Id, body: types.Terminate, w: Tx) -> types.Terminated:
    def apply():
        db, t = w.db, w.task
        d = l.delivery(w, delivery_id)
        l.unlocked(db, d)
        state(t, body.expected_state_version)
        if not any(l.attempt(db, a, "PUSH") for a in l.rows(db, d)):
            invalid()
        refs = l.legacy(db, d, body)
        d.status = "PARTIAL_TERMINATED"
        d.context = dict(d.context, termination=body.model_dump())
        from .lifecycle import close

        close(db, t, d, d.status)
        return result(
            w,
            d,
            delivery_status=d.status,
            counts_as_success=False,
            can_enter_acceptance=False,
            legacy_mrs_preserved=refs,
        )

    return w.run("terminate", body, apply, task_id=task_id)


@router.post("/{delivery_id}/refresh-merge-status")
def refresh(task_id: i.Id, delivery_id: i.Id, body: types.Refresh, w: Tx) -> types.RefreshResult:
    def apply():
        d = l.delivery(w, delivery_id, False)
        git = remote(w)
        result = []
        if body.repo_keys and not set(body.repo_keys) <= set(d.context["plan"]):
            fail(404)
        for a in l.rows(w.db, d):
            if not a.mr_ref or (body.repo_keys and a.repo_key not in body.repo_keys):
                continue
            require_access(w, [a.repo_key])
            try:
                item = git.service.fetch_mr_observation(
                    d.run_id + "/" + a.repo_key, int(a.mr_ref[1:]), repo_key=a.repo_key
                )
                if item["sha"] != a.tested_commit or item["merge_state"] not in (
                    "OPENED",
                    "MERGED",
                    "CLOSED",
                ):
                    raise ValueError()
                status = a.merge_state = item["merge_state"]
            except (httpx.HTTPError, ValueError, OSError, KeyError):
                status = "UNKNOWN"
            at = l.attempt(w.db, a, "MR")
            if at:
                l.observe(w.db, at, a.mr_ref, status)
            result.append(
                dict(
                    repo_key=a.repo_key,
                    mr_ref=a.mr_ref,
                    merge_state=status,
                    observed_at=iso(m.utcnow()),
                    last_verified_at=l.observed(w.db, a, True),
                    refresh_succeeded=status != "UNKNOWN",
                    error_reason="UNAVAILABLE" if status == "UNKNOWN" else None,
                )
            )
        return dict(delivery_id=d.id, repositories=result, operation_id=w.key)

    return w.run("refresh", body, apply, task_id=task_id)
