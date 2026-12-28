"""Explicitly injected per approved delivery. No registration in the product."""

import re
from threading import Lock
import httpx

FIRST = {
    "3b6fe38d4721446c9ca52461bca26929",
    "8ccb3a0809e44d91b9635031ee8cb128",
    "bc300ddab8d346e1973817a63bcbd374",
    "6db4028cd069431094d7267416b8dd1b",
}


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
        self.lost = 0
        self.frozen = False

    def __call__(self, req, kind, previous):
        with self._lock:
            key = req.repo_key
            effect = (key, kind)
            if (
                self.frozen
                or (req.task_id, req.revision_id, req.delivery_id) != self.ids
                or req.source_branch != self.source
                or req.target_branch != "g3-190-2471-receipt"
                or previous is not None
                or kind not in ("MR", "PUSH")
                or req.gitlab_project_path != "mall-core/" + key
                or req.remote_url != "https://127.0.0.1:19443/mall-core/" + key + ".git"
                or key not in self.approved
                or req.tested_commit_sha != self.approved[key]
                or effect in self.attempts
            ):
                raise ValueError("outside drill")
            self.attempts.add(effect)
            self.frozen = True
            result = self._perform(req, kind, previous)
            if effect == ("shop-web", "MR"):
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
