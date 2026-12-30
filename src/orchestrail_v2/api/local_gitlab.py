"""Run-scoped bare repositories and an in-process, persistent REST fixture."""

import json
import os
import secrets
import tempfile
from pathlib import Path
from subprocess import CalledProcessError

import httpx

from orchestrail_v2.delivery.builtin_gitlab import BuiltinGitLabDeliveryService
from orchestrail_v2.delivery.port import RepoDeliveryRequest

from ..diagnostics import PrivateDict, child_call
from . import lab
from .errors import fail

SCOPES = frozenset({"write_repository", "api"})


class LocalGitLab:
    def __init__(self):
        root = lab.root()
        if not any(
            p.resolve() in root.parents for p in (Path(tempfile.gettempdir()), Path("/tmp"))
        ) or not os.getenv("ORCHESTRAIL_LAB"):
            raise ValueError("pilot requires a private temporary lab")
        if os.getenv("ORCHESTRAIL_MINIO") or os.getenv("ORCHESTRAIL_DOCKER_IMAGE"):
            raise ValueError("pilot requires local fixtures")
        self.root = root / "private-remotes"
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.secret = secrets.token_hex(24)
        self.project = "mall-core"
        self.scopes = SCOPES
        self.requests = []
        self.pushes = []
        self.faults = {}
        self.denied = set()
        self.offline = False
        self.protection = 1
        self.service = BuiltinGitLabDeliveryService(
            gitlab_base_url="https://fixture.invalid",
            credential_provider=self.credentials,
            http_client=httpx.Client(transport=httpx.MockTransport(self.rest), trust_env=False),
        )

    def credentials(self, key):
        if self.project != "mall-core" or self.scopes != SCOPES or key not in lab.FILES:
            fail(
                422,
                "REAL_DELIVERY_NOT_ENABLED",
                project_id="mall-core",
                missing_items=["project_token_scope"],
            )
        return "pilot", self.secret

    def bare(self, run, key):
        lab.tree(run, key)
        path = self.root / run / key
        if path.resolve() != path or lab.root() != self.root.parent:
            raise ValueError("unsafe remote")
        return path

    def seed(self, run, key, head):
        # The isolated drill creates its own target after seeding the demo baseline.
        branch = lab.TEMPLATE_BRANCH
        path = self.bare(run, key)
        if path.exists():
            return
        path.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            p = Path(temp) / "remote"
            p.mkdir()
            lab.git(p, "init", "--bare", "-b", branch)
            src = lab.tree(run, key)
            # Transfer only the baseline, never an unapproved commit.
            import subprocess

            env = PrivateDict({
                "PATH": os.environ["PATH"],
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_ALLOW_PROTOCOL": "",
            })
            pack = child_call(
                subprocess.check_output,
                ["git", "pack-objects", "--stdout", "--revs"],
                input=(head + "\n").encode(),
                cwd=src,
                env=env,
                stderr=subprocess.PIPE,
            )
            child_call(
                subprocess.run,
                ["git", "unpack-objects"],
                cwd=p,
                input=pack,
                env=env,
                capture_output=True,
                check=True,
            )
            lab.git(p, "update-ref", "refs/heads/" + branch, head)
            (p / "mrs.json").write_text("[]")
            p.rename(path)

    def request(self, run, row, branch):
        from orchestrail_v2.api.drill190 import target

        k = row.repo_key
        destination = target(self)
        if row.target_branch != destination:
            raise ValueError("target mismatch")
        return RepoDeliveryRequest(
            row.delivery_id,
            row.task_id,
            row.revision_id,
            k,
            str(lab.tree(run, k)),
            str(self.bare(run, k)),
            run + "/" + k,
            branch,
            destination,
            row.tested_commit,
            "Pilot " + k,
            "Tested " + row.tested_commit + " previous " + (row.previous_mr_ref or ""),
            frozen_target_head=row.target_head if destination != "main" else None,
        )

    def head(self, run, key, branch):
        return self.service.fetch_branch_head(run + "/" + key, branch, repo_key=key)

    def history_count(self, run, key, expected, actual):
        if not actual:
            return 0
        return len(self.service.commit_history(run + "/" + key, expected, actual, repo_key=key))

    def rest(self, req):
        _, _, _, _, run, key, route, *tail = req.url.path.split("/")
        if req.headers.get("PRIVATE-TOKEN") != self.secret:
            return httpx.Response(403)
        self.requests.append((key, req.method, route))
        if self.offline:
            raise httpx.ReadTimeout("offline")
        path = self.bare(run, key)

        def head(branch):
            try:
                return lab.git(path, "rev-parse", "--verify", "refs/heads/" + branch)
            except CalledProcessError:
                return None

        if route == "members":
            return httpx.Response(
                200, json={"can_push": (tail[-1], key, "write") not in self.denied}
            )
        if route == "repository" and tail[0] == "compare":
            import re

            start, end = req.url.params["from"], req.url.params["to"]
            if not all(re.fullmatch("[0-9a-f]{40}", s) for s in (start, end)):
                return httpx.Response(422)
            commits = lab.git(path, "rev-list", start + ".." + end).splitlines()
            return httpx.Response(200, json={"commits": [{"id": sha} for sha in commits]})
        if route == "repository":
            sha = head("/".join(tail[1:]))
            return httpx.Response(200, json={"commit": {"id": sha}}) if sha else httpx.Response(404)
        if route != "merge_requests":
            return httpx.Response(404)
        store = path / "mrs.json"
        items = json.loads(store.read_text())
        for item in items:
            item["sha"] = head(item["source_branch"])
        selected = [
            a
            for a in items
            if (not tail or str(a["iid"]) == tail[0])
            and all(a.get(k) == v for k, v in req.url.params.items())
        ]
        if req.method == "GET":
            if not tail:
                return httpx.Response(200, json=selected)
            return (
                httpx.Response(200, json=selected[0]) if len(selected) == 1 else httpx.Response(404)
            )
        fault = self.faults.pop((key, "MR"), None)
        if fault == "before":
            raise httpx.ReadTimeout("timeout")
        data = json.loads(req.content)
        if req.method == "POST" and not tail:
            iid = len(items) + 1
            item = dict(
                data,
                iid=iid,
                state="opened",
                sha=head(data["source_branch"]),
                web_url=f"https://fixture.invalid/{run}/{key}/-/merge_requests/{iid}",
            )
            items.append(item)
        elif req.method == "PUT" and len(selected) == 1 and selected[0]["state"] == "opened":
            item = selected[0]
            item.update(data)
        else:
            return httpx.Response(409)
        tmp = store.with_suffix(".tmp")
        tmp.write_text(json.dumps(items))
        tmp.replace(store)
        if fault == "after":
            raise httpx.ReadTimeout("lost receipt")
        return httpx.Response(200, json=item)

    def perform(self, req, kind, previous):
        from orchestrail_v2.api.drill190 import check_request

        check_request(self, req, kind, previous)
        if kind == "PUSH":
            fault = self.faults.pop((req.repo_key, kind), None)
            if fault == "before":
                raise httpx.ReadTimeout("timeout")
            # Only a path derived here may reach the built-in push implementation.
            run, key = req.gitlab_project_path.split("/")
            if req.remote_url != str(self.bare(run, key)) or req.worktree_path != str(
                lab.tree(run, key)
            ):
                raise ValueError("untrusted pilot destination")
            result = self.service.push_branch(req)
            self.pushes.append((key, req.source_branch, req.tested_commit_sha))
            if fault == "after":
                raise httpx.ReadTimeout("lost receipt")
            return result
        return self.service.upsert_mr(req, previous=previous)
