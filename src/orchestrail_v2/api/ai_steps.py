"""Only validated proposals reach Git. Returned manual edits are committed verbatim."""

from contextlib import contextmanager
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from sqlalchemy import select
from ..persistence import models as m
from ..ai.runtime import claim
from ..workspace import changes, planning
from ..ai.port import CoderProfile, ReviewerProfile, CODER
from ..ai.ledger import metadata
from ..ai.redaction import clean
from . import lab, engine as e
from .control import uid, fingerprint
from .errors import fail


def review_diffs(run, data):
    diffs = {
        key: lab.git(lab.tree(run.id, key), "diff", "--no-ext-diff", "--binary",
                     data["heads"][key], sha)
        for key, sha in data["commits"].items()
    }
    for change in data.get("manual_ranges", []):
        key = change["repo_key"]
        diffs[key] += "\nManual handover:\n" + lab.git(
            lab.tree(run.id, key), "diff", "--no-ext-diff", "--binary",
            change["base"], change["head"])
    if data.get("real_git"):
        # Git uses an all-zero index for creates/deletes. Drop the redundant index
        # metadata, never a hunk line. The tested commit map carries object identity.
        return {k: re.sub(r"(?m)^index [0-9a-f]+\.\.[0-9a-f]+(?: [0-7]+)?\n?", "", v)
                for k, v in diffs.items()}
    return diffs


def prepare(db, t, p, r, x, v):
    d = x.data
    plan = db.get(m.PlanVersionRow, r.approved_plan_id)
    context = dict(
        plan=plan.snapshot["plan"],
        testcases=plan.snapshot["testcases"],
        phase=x.phase,
        report=d["reports"][-1] if d["reports"] else None,
    )
    if x.phase == "REVIEW":
        if any(change["repo_key"] not in d["commits"] for change in d.get("manual_ranges", [])):
            return e.transition(db, t, x, "WORKSPACE_DRIFT")
        diffs = review_diffs(r, d)
        if d.get("real_git"):
            context.update(workspace_kind="REAL_GIT")
        context.update(diffs=diffs, manual=d["manual"], objections=d.get("objections", []))
        return claim(db, t, p, r, x, ReviewerProfile, context)
    if d.get("real_git"):
        for key in d["keys"]:
            e.guard(db, t, p, r, x, r.attempt_fence_token, key)
        context.update(planning.code_context(r, d))
        return claim(db, t, p, r, x, CoderProfile, context)
    files = {}
    for key in d["keys"]:
        e.guard(db, t, p, r, x, r.attempt_fence_token, key)
        git = db.info.get("pilot")
        if db.info.get("stage_gitlab") and v.delivery_mode == "REAL":
            from ..infra.gitlab import enabled

            if not enabled(p) or key not in d.get("gitlab_heads", {}):
                return e.transition(db, t, x, "WRITE_GRANT_MISSING", resume=x.phase)
            path = lab.tree(r.id, key)
            if not path.exists() or (
                not d["commits"] and lab.git(path, "rev-parse", "HEAD") != d["gitlab_heads"][key]
            ):
                return e.transition(db, t, x, "WORKSPACE_DRIFT")
        elif getattr(git, "live", False) and v.delivery_mode == "REAL":
            from ..infra.gitlab import enabled

            if not enabled(p):
                fail(422, "REAL_DELIVERY_NOT_ENABLED")
            path = git.prepare(r.id, key, t.owner_user_id)
        else:
            path = lab.prepare(r.id, key, key in (p.admission or {}).get("already_paid", []))
        if "drill_target" in d:
            from .drill190 import scope

            drill = scope(git)
            if not drill or e.tracking(d) != drill.target:
                fail(409, "APPROVAL_BINDING_INVALIDATED")
            drill.check(t, r, d["keys"])
            if (
                not getattr(git, "live", False)
                and not d["commits"]
                and not lab.git(path, "branch", "--list", drill.target)
            ):
                lab.git(path, "branch", drill.target, "HEAD")
        name = lab.FILES[key]
        files[key] = dict(path=name, content=(path / name).read_text())
    if not d["commits"]:
        originals = lab.snapshot(r.id, d["keys"])
        if any(
            sha != lab.git(lab.tree(r.id, k), "rev-parse", e.tracking(d))
            for k, sha in originals.items()
        ):
            return e.transition(db, t, x, "WORKSPACE_DRIFT")
    context.update(files=files, page=d.get("generation") if d.get("repair_heads") else None)
    return claim(db, t, p, r, x, CoderProfile, context)


@contextmanager
def rollback_tree(run, keys):
    # Include linked worktree refs, index and objects so partial commits disappear too.
    with tempfile.TemporaryDirectory(dir=lab.root()) as tmp:
        paths = []
        for k in keys:
            tree = lab.tree(run, k)
            for path in (tree, tree.with_name(k + ".base")):
                paths.append(path)
                shutil.copytree(path, Path(tmp) / path.name, symlinks=True)
        try:
            yield
        except BaseException:
            for path in paths:
                shutil.rmtree(path)
                shutil.move(Path(tmp) / path.name, path)
            raise


def apply(db, t, p, r, x, j, output, a):
    d = x.data
    v = db.get(m.TaskRevisionRow, r.revision_id)
    if e.drift(r, d, p) or not lab.matches(r.id, d["commits"]):
        raise ValueError
    if j.profile.role == CODER:
        if d.get("real_git"):
            if planning.code_context(r, d)["files"] != j.context["files"]:
                raise ValueError("workspace drift")
            try:
                with changes.rollback(r.id, d["keys"]):
                    e.implement(db, t, p, r, x, v, j.token, output["files"], usage=a.id)
                    if db.info.get("scope") and x.data["commits"] == (d["commits"] or d["heads"]):
                        raise ValueError("empty change")
                    db.flush()
            except subprocess.SubprocessError:
                raise ValueError from None
            return
        for k, f in j.context["files"].items():
            path = lab.tree(r.id, k)
            if (
                (path / f["path"]).read_text() != f["content"]
                or lab.git(path, "status", "--porcelain", "--ignored")
                or lab.git(path, "remote")
                or (
                    not d["commits"]
                    and lab.git(path, "rev-parse", e.tracking(d))
                    != lab.git(path, "rev-parse", "HEAD")
                )
            ):
                raise ValueError
        try:
            with rollback_tree(r.id, d["keys"]):
                e.implement(
                    db,
                    t,
                    p,
                    r,
                    x,
                    v,
                    j.token,
                    {f["repo_key"]: f["content"] for f in output["files"]},
                )
                db.flush()
        except subprocess.CalledProcessError:
            raise ValueError from None
        return
    report = d["reports"][-1]
    plan = db.get(m.PlanVersionRow, r.approved_plan_id)
    if (
        report["outcome_category"] != "PASS"
        or report["tested_commits_map"] != d["commits"]
        or set(d["keys"]) != set(d["commits"])
        or report["testcase_digest"] != plan.testcase_artifact_ref
        or output["reviewed_commits_map"] != d["commits"]
        or not d["manual"].keys() <= j.context["diffs"].keys()
    ):
        raise ValueError
    coder = db.scalar(
        select(m.Usage)
        .filter_by(run_id=r.id, role_profile=CODER, status="SUCCEEDED")
        .order_by(m.Usage.step_no.desc())
    )
    hetero = (
        None if a.executor_mode == "deterministic" or not coder else coder.model_id != a.model_id
    )
    session = fingerprint(uid())

    def issues(items, severity):
        result = []
        for i, item in enumerate(items):
            key = item["repo_key"] + (f"-{i}" if i else "")
            result.append(dict(**item, id=key, issue_id=key, severity=severity, status="OPEN"))
        return result

    resolutions = {i["id"]: i["status"] for i in output["objection_resolutions"]}
    review = dict(
        **metadata(a),
        review_id=uid(),
        reviewer_profile="INDEPENDENT_REVIEWER",
        reviewer_identity="readonly:" + session + (" 同模型独立会话" if hetero is False else ""),
        isolated_session_id=session,
        heterogeneous_model=hetero,
        reviewed_commits_map=d["commits"],
        covers_manual_changes=True,
        verdict=output["verdict"],
        blocking_issues=issues(output["blocking_issues"], "BLOCKING"),
        advisory_notes=issues(output["advisory_notes"], "ADVISORY"),
        objections=[dict(clean(i), status=resolutions[i["id"]]) for i in d.get("objections", [])],
        refs=[
            plan.plan_artifact_ref,
            plan.testcase_artifact_ref,
            fingerprint(j.context["diffs"]),
            fingerprint(report),
            fingerprint(d["manual"]),
        ],
    )
    e.finish_review(db, t, p, r, x, v, review, usage=a.id)
