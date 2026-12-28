"""Explicit attachment to one isolated approved delivery. No automatic activation."""

import re
from threading import Lock
import httpx

from .drill190 import FIRST as FIRST, isolated


class ReceiptGuard:
    """Wrap LiveGitLab.perform only on an isolated, one-delivery adapter."""

    def __init__(self, perform, *, task, run, revision, delivery, approved):
        ids = {task, run, revision, delivery}
        if (
            len(ids) != 4
            or ids & FIRST
            or not all(re.fullmatch("[a-f0-9]{32}", i) for i in ids)
            or set(approved) != {"order-api", "shop-web"}
            or not all(re.fullmatch("[a-f0-9]{40}", sha) for sha in approved.values())
        ):
            raise ValueError("invalid scope")
        self.ids = (task, revision, delivery)
        self.source = "orchestrail/" + run + "-1"
        self.approved = dict(approved)
        self._perform = perform
        self._lock = Lock()
        self.attempts = set()
        self.previous = {}
        self.lost = 0
        self.frozen = False

    def destination(self, req):
        return (
            req.gitlab_project_path == "mall-core/" + req.repo_key
            and req.remote_url
            == "https://127.0.0.1:19443/mall-core/" + req.repo_key + ".git"
        )

    def __call__(self, req, kind, previous):
        with self._lock:
            key = req.repo_key
            effect = (key, kind)
            if (
                self.frozen
                or (req.task_id, req.revision_id, req.delivery_id) != self.ids
                or req.source_branch != self.source
                or req.target_branch != "g3-190-2471-receipt"
                or previous != self.previous.get(key)
                or kind not in ("MR", "PUSH")
                or not self.destination(req)
                or key not in self.approved
                or req.tested_commit_sha != self.approved[key]
                or effect in self.attempts
            ):
                raise ValueError("outside drill")
            self.attempts.add(effect)
            self.frozen = True
            result = self._perform(req, kind, previous)
            if not self.previous and effect == ("shop-web", "MR"):
                if (
                    result.real_remote_writes != 1
                    or result.remote_head_sha != req.tested_commit_sha
                    or not re.fullmatch(r"!(?:[2-9]|[1-9][0-9]+)", result.mr_ref or "")
                ):
                    raise ValueError("unexpected receipt")
                self.lost += 1
                raise httpx.ReadTimeout("isolated post-acceptance drill")
            self.frozen = False
            return result


class _LocalLoss(ReceiptGuard):
    def destination(self, req):
        from pathlib import Path
        from . import lab

        run = self.source.split("/")[1][:-2]
        return (
            req.repo_key in self.approved
            and req.gitlab_project_path == run + "/" + req.repo_key
            and Path(req.remote_url)
            == lab.root() / "private-remotes" / run / req.repo_key
            and Path(req.worktree_path) == lab.tree(run, req.repo_key)
        )


def arm(factory, delivery_id):
    """Install once in the isolated executor, only after the normal approval commits."""
    from ..persistence import models as m
    from . import ledger
    from .pilot import check_time
    from .local_gitlab import LocalGitLab

    drill = isolated(factory)
    if not drill or drill.target != "g3-190-2471-receipt" or delivery_id in FIRST:
        raise ValueError("not the receipt drill")
    with factory() as db:
        git = db.info["pilot"]
        delivery = db.get(m.DeliveryRow, delivery_id)
        if (
            not delivery
            or delivery.run_id != drill.run
            or delivery.mode != "REAL"
            or delivery.status != "APPROVED_PENDING_EXEC"
        ):
            raise ValueError("not a fresh approved delivery")
        ledger.check_scope(db, git, delivery)
        check_time(db.get(m.DecisionRow, delivery.decision_id))
        bound = ledger.rows(db, delivery)
        prior = db.get(m.Execution, drill.run).data.get("prior_delivery")
        previous = {}
        perform = git.perform
        if prior:
            old = db.get(m.DeliveryRow, prior)
            ledger.check_scope(db, git, old)
            if old.status != "ALL_VERIFIED" or old.id == delivery.id:
                raise ValueError("unverified prior")
            previous = {a.repo_key: a.mr_ref for a in ledger.rows(db, old)}
            if not all(previous.values()):
                raise ValueError("missing MR")
            if isinstance(perform, ReceiptGuard):
                if (
                    perform.ids != (drill.task, drill.revision, prior)
                    or perform.lost != 1
                ):
                    raise ValueError("unexpected guard")
                perform = perform._perform
        elif isinstance(perform, ReceiptGuard):
            raise ValueError("already armed")
        if any(
            a.repo_status != "PENDING"
            or a.action_kind != ("UPDATE_MR" if prior else "CREATE_MR")
            or a.previous_mr_ref != previous.get(a.repo_key)
            or ledger.attempt(db, a, "PUSH")
            or ledger.attempt(db, a, "MR")
            for a in bound
        ):
            raise ValueError("unexpected prior effects")
        guard = _LocalLoss if type(git) is LocalGitLab else ReceiptGuard
        git.perform = guard(
            perform,
            task=drill.task,
            run=drill.run,
            revision=drill.revision,
            delivery=delivery.id,
            approved={a.repo_key: a.tested_commit for a in bound},
        )
        git.perform.previous = previous
        return git.perform
