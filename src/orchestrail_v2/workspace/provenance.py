"""Authenticated execution checkpoints. A node records work but cannot extend its lease."""

import hmac
import re

from sqlalchemy import select

from ..ai.port import CODER, REVIEW
from ..api import lab
from ..api.control import fingerprint
from ..node.auth import trust
from ..persistence import models as m
from . import changes, git, registry


def require(ok):
    if not ok:
        raise ValueError("invalid execution checkpoint")


def _mac(secret, receipt, previous, entry):
    digest = fingerprint([receipt, previous, entry])
    return hmac.digest(secret, b"execution-checkpoint-v1/" + digest.encode(), "sha256").hex()


def _state(run, data):
    return fingerprint(
        [
            run.approved_plan_id,
            data["keys"],
            data["heads"],
            data["integration_heads"],
            data["registry_binding"],
            data["baselines"],
            data["target_branches"],
            data["real_git"],
            data["preview_mode"],
            data.get("optional_checks", {}),
            data.get("manual_ranges", []),
            data["reports"],
            data["reviews"],
            data.get("pending_commands", []),
        ]
    )


def _plan(db, task, run, data):
    plan = db.get(m.PlanVersionRow, run.approved_plan_id, with_for_update={"read": True})
    require(
        plan
        and plan.run_id == run.id
        and plan.content_hash == fingerprint(plan.snapshot)
        and plan.plan_artifact_ref == fingerprint(plan.snapshot["plan"])
        and plan.testcase_artifact_ref == fingerprint(plan.snapshot["testcases"])
        and plan.repo_baselines_json == data["baselines"]
        and sorted(data["keys"]) == sorted(plan.snapshot["confirmed_repos"])
    )
    decision = db.scalar(
        select(m.DecisionRow)
        .filter_by(
            run_id=run.id,
            task_id=task.id,
            revision_id=run.revision_id,
            org_id=task.org_id,
            owner_user_id=task.owner_user_id,
            target_ref=plan.id,
            binding_hash=plan.content_hash,
            status="RESOLVED",
        )
        .where(m.DecisionRow.decision_type.in_(("PLAN_CONFIRM", "STEPS_SUPPLEMENT_CONFIRM")))
        .with_for_update(read=True)
    )
    require(
        decision
        and decision.resolution["action"] == "CONFIRM"
        and decision.resolution["actor_id"] == task.owner_user_id
    )
    return fingerprint([plan.id, plan.content_hash, decision.id, decision.resolution])


def _usage(db, task, run, key, role):
    from ..ai.drivers.engineer import MODEL

    row = db.get(m.Usage, key)
    require(
        row
        and row.task_id == task.id
        and row.org_id == task.org_id
        and row.run_id == run.id
        and row.revision_id == run.revision_id
        and row.role_profile == role
        and row.status == "SUCCEEDED"
        and row.executor_mode == "cli_agent"
        and row.model_id == MODEL
    )


def _delta(run, project, before, after, *, patches=None):
    # Compare each direct parent, not just ancestry. A merged, skipped or
    # unrecorded intermediate commit cannot enter a verified execution chain.
    require(before.keys() == after.keys())
    result = {}
    for key, head in after.items():
        parent = before[key]
        if head == parent:
            continue
        require(re.fullmatch("[0-9a-f]{40}", head))
        path = git.linked(lab.root(), run.id, key, project.id)
        # Inspect the actual commit object. Revision traversal can honor local grafts.
        require(not lab.git(path, "replace", "-l"))
        raw = git.command(
            lab.root(), path, "--no-replace-objects", "cat-file", "commit", head, binary=True
        )
        parents = [
            row for row in raw.partition(b"\n\n")[0].splitlines() if row.startswith(b"parent ")
        ]
        require(parents == [b"parent " + parent.encode()])
        names = lab.git(path, "diff", "--name-only", "--no-renames", "-z", parent, head)
        changed = {changes.name(item) for item in names.split("\0") if item}
        require(changed)
        if patches is not None:
            approved = {patch["path"]: patch for patch in patches if patch["repo_key"] == key}
            require(changed == approved.keys())
            for name, patch in approved.items():
                if patch["operation"] == "DELETE":
                    require(not lab.git(path, "--literal-pathspecs", "ls-tree", head, "--", name))
                else:
                    require(
                        git.command(
                            lab.root(), path, "cat-file", "blob", head + ":" + name, binary=True
                        )
                        == patch["content"].encode()
                    )
        result[key] = lab.git(path, "diff", "--no-ext-diff", "--binary", parent, head)
    return result


def record(db, task, project, run, execution, kind, *, usage=None, patches=None):
    """Called inside the transaction which applied a checked CLI proposal or returned work."""
    scope = db.info["scope"]
    data, snap = execution.data, run.workspace_snapshot
    require(
        scope.role == "node"
        and scope.matches(task, project, run, db.get(m.TaskRevisionRow, run.revision_id))
    )
    history = snap.get("execution", [])
    previous = history[-1] if history else None
    require(previous or kind == "DEVELOP")
    commits = data["commits"]
    before = previous["commits"] if previous else data["heads"]
    if kind in ("DEVELOP", "FIX", "RETURNING"):
        manual = kind == "RETURNING"
        delta = _delta(run, project, before, commits, patches=None if manual else patches)
        if manual:
            require(delta.keys() <= set(data["requested"]))
        else:
            require(delta and delta.keys() == {p["repo_key"] for p in patches})
            _usage(db, task, run, usage, CODER)
    else:
        require(kind in ("TEST", "REVIEW") and commits == before)
        delta = {}
        if kind == "REVIEW":
            _usage(db, task, run, usage, REVIEW)
    entry = dict(
        kind=kind,
        phase=execution.phase,
        commits=commits,
        usage=usage,
        diff=fingerprint(delta),
        manual=fingerprint(data["manual"]),
        state=_state(run, data),
        plan=_plan(db, task, run, data),
    )
    tag = _mac(
        trust(run.node_id)["key"].encode(),
        snap["staged"],
        previous["tag"] if previous else None,
        entry,
    )
    run.workspace_snapshot = dict(snap, execution=[*history, dict(entry, tag=tag)])


def history(run, commits, execution=None):
    snap = run.workspace_snapshot
    events = snap["execution"]
    require(type(events) is list and events and events[0]["kind"] == "DEVELOP")
    secret = trust(run.node_id)["key"].encode()
    previous = None
    for event in events:
        entry = dict(event)
        tag = entry.pop("tag")
        require(hmac.compare_digest(tag, _mac(secret, snap["staged"], previous, entry)))
        previous = tag
    require(events[-1]["commits"] == commits)
    if execution is not None:
        require(
            execution.run_id == run.id
            and execution.data["commits"] == commits
            and events[-1]["state"] == _state(run, execution.data)
        )
    return events


def _replacements(db, task, project, run, commits):
    """A status change alone cannot release a quarantined item. Never read its raw bucket."""
    from ..api.control import expired
    from ..api.evidence import read

    for item in db.scalars(
        select(m.ArtifactRow).filter_by(run_id=run.id, storage_bucket="evidence-quarantine")
    ):
        require(
            item.sanitization_status == "REPLACED"
            and item.org_id == task.org_id
            and item.task_id == task.id
            and item.revision_id == run.revision_id
            and item.tested_commits_hash == fingerprint(commits)
        )
        for audit in db.scalars(
            select(m.AuditRow).filter_by(
                action="verify-copy", org_id=task.org_id, task_id=task.id, project_id=project.id
            )
        ):
            op = db.get(m.OperationRow, (task.org_id, audit.operation_id))
            if (
                op
                and op.action == audit.action
                and op.actor_user_id == audit.actor_id
                and op.target_id == task.id
                and op.http_status == 200
                and op.payload_hash == audit.record["payload_hash"]
                and op.response_json.get("artifact_id") == item.id
                and op.response_json.get("verified") is True
            ):
                require(
                    audit.actor_id != task.owner_user_id
                    and db.info["scope"].allowed(
                        db,
                        dict(id=audit.actor_id, org_id=task.org_id),
                        project,
                        "INDEPENDENT_SECURITY",
                    )
                )
                break
        else:
            raise ValueError()
        copy = db.scalars(
            select(m.ArtifactRow).filter_by(
                org_id=task.org_id,
                task_id=task.id,
                run_id=run.id,
                revision_id=run.revision_id,
                step_id=item.step_id,
                tested_commits_hash=item.tested_commits_hash,
                sanitization_status="CLEAN",
                storage_bucket="evidence-clean",
            )
        ).one()
        require(not expired(copy.user_access_until))
        read(copy)


def evidence(db, task, project, run, execution):
    """Reconstruct the approved chain and check actual clean evidence, not just JSON fields."""
    from ..api import engine, simulation
    from ..api.ai_steps import review_diffs

    data = execution.data
    commits = data["commits"]
    events = history(run, commits, execution)
    require(events[-1]["manual"] == fingerprint(data["manual"]))
    keys = set(data["keys"])
    rows = registry.registry(project)
    require(
        keys
        and len(keys) == len(data["keys"])
        and keys == commits.keys() == data["heads"].keys()
        and data["real_git"]
        and all(rows[key].modifiable for key in keys)
        and data["target_branches"] == {k: rows[k].default_target_branch for k in keys}
        and not keys.intersection(data["integration_heads"])
        and data["heads"] | data["integration_heads"] == run.workspace_snapshot["heads"]
        and data["registry_binding"] == registry.binding(project)
        and not engine.drift(run, data, project)
        and engine.writable(db, task, project, execution, keys)
        and not data.get("pending_commands")
        and not db.scalar(
            select(m.ArtifactRow.id).filter_by(run_id=run.id, sanitization_status="QUARANTINED")
        )
    )
    _replacements(db, task, project, run, commits)
    approval = _plan(db, task, run, data)
    require(all(event["plan"] == approval for event in events))
    # A truncated signed prefix cannot hide a later successful CLI step.
    used = db.scalars(
        select(m.Usage.id)
        .filter_by(run_id=run.id, status="SUCCEEDED")
        .where(m.Usage.role_profile.in_((CODER, REVIEW)))
        .order_by(m.Usage.step_no)
    )
    require(list(used) == [event["usage"] for event in events if event["usage"]])
    before = data["heads"]
    for event in events:
        after = event["commits"]
        kind = event["kind"]
        if kind in ("DEVELOP", "FIX", "REVIEW"):
            _usage(db, task, run, event["usage"], REVIEW if kind == "REVIEW" else CODER)
        delta = _delta(run, project, before, after)
        require(event["diff"] == fingerprint(delta))
        before = after
    diffs = review_diffs(run, data)
    require(any(diffs.values()))
    if data["reports"]:
        require(simulation.tested_evidence(db, task, project, run, data))
        simulation.screenshot_evidence(
            db,
            run,
            data["reports"][-1],
            commits,
            data["preview_mode"] == registry.HEADLESS,
            lambda _: require(False),
        )
    if data["reviews"]:
        review = data["reviews"][-1]
        plan = db.get(m.PlanVersionRow, run.approved_plan_id)
        require(
            simulation.reviewed(data)
            and review["executor_mode"] == "cli_agent"
            and review["refs"][:3]
            == [plan.plan_artifact_ref, plan.testcase_artifact_ref, fingerprint(diffs)]
        )
    if execution.phase in ("RETURNING", "OWNER_HANDOVER", "STOPPING_AGENT_FOR_HANDOVER"):
        requested = set(data["requested"])
        require(requested and requested <= keys)
        handover = db.get(m.AuditRow, (task.org_id, data["operation"]))
        require(
            handover
            and handover.action == "handover"
            and handover.actor_id == task.owner_user_id
            and handover.task_id == task.id
            and handover.project_id == project.id
            and handover.record["http_status"] == 202
            and set(handover.record["repos"]) == requested
        )
        if execution.phase == "RETURNING":
            require(lab.workspace_hash(run.id, data["keys"]) == data["returned_hash"])
    if execution.phase in ("TEST", "REVIEW", "PREFLIGHT"):
        require(events[-1]["phase"] == execution.phase)
    if execution.phase == "PREFLIGHT":
        require(
            events[-1]["kind"] == "REVIEW"
            and data["reviews"]
            and keys <= engine.rights(project, task, "accept")
            and {k for k in keys if commits[k] != data["heads"][k]}
            <= engine.rights(project, task, "deliver")
        )
    elif execution.phase == "REVIEW":
        require(events[-1]["kind"] == "TEST" and data["reports"])
    else:
        require(
            execution.phase
            in ("TEST", "OWNER_HANDOVER", "RETURNING", "STOPPING_AGENT_FOR_HANDOVER", "PAUSED")
        )
