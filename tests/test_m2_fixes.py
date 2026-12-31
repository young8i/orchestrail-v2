"""M-2 review regressions. All checkout, authentication and processes are synthetic."""

import json
import os
import secrets
import time
from pathlib import Path
from types import SimpleNamespace as Stub
from uuid import uuid4

import pytest
from fastapi import HTTPException

from orchestrail_v2.api import engine, lab
from orchestrail_v2.infra import gitlab
from orchestrail_v2.persistence import models as m
from orchestrail_v2.workspace import git, registry, staging
from test_generic_gitlab_server import OWNER, PROJECT, REPO, TARGETS, server as loopback
from test_generic_repo_workspace import seed
from test_m2_runtime import (
    ORG,
    SECURITY,
    binding,
    business,
    dispatched,
    drive,
    login,
    submit,
)
from test_mn01_fullstack import private
from test_mn01_review import home as installation

home = installation
server = loopback


def test_missing_install_never_ready(home, monkeypatch):
    import engineer197
    import m2_engineer

    monkeypatch.setattr(engineer197, "APP", home.ROOT)
    monkeypatch.setattr(engineer197, "ACCOUNT", home.ROOT)
    monkeypatch.setattr(engineer197, "CLI", home.ROOT / "missing")
    with pytest.raises((ValueError, OSError)):
        m2_engineer.Business(home.ROOT).provider(time.monotonic() + 5, lambda: True)


def test_writes_scoped_to_resource_and_method(home, monkeypatch):
    with business(home, monkeypatch) as w:
        submit(w)
        assert drive(w.node, w.run)
        data = w.get()
        plan = data["plan_versions"][0]
        cases = w.path + "/plans/" + plan["plan_version_id"] + "/testcases"
        next_draft = w.path + "/next-revision-draft"
        draft = dict(
            goal="Next", acceptance_criteria=[dict(id="A1", title="T", expected="E")]
        )
        edit = dict(
            expected_state_version=w.version(),
            expected_todo_version=1,
            plan="New plan",
            testcases=plan["testcases"],
        )

        def put(client, path, body):
            return client.put(path, json=body, headers={"Idempotency-Key": uuid4().hex})

        assert put(w.client, next_draft, draft).status_code == 200
        edited = put(w.client, cases, edit)
        assert edited.status_code == 200 and edited.json()["todo_version"] == 2
        with login(w, "INDEPENDENT_SECURITY", SECURITY) as reviewer:
            for path, body in ((cases, edit), (next_draft, draft)):
                assert put(reviewer, path, body).status_code == 403
        for path in (
            cases + "/",
            next_draft + "/x",
            cases.replace("testcases", "steps-supplement"),
            w.path + "/plans/" + uuid4().hex + "/testcases",
            "tasks/" + uuid4().hex + "/next-revision-draft",
            w.path,
            next_draft.replace("draft", "%64raft"),
            w.path + "/deliveries/simulate",
        ):
            assert put(w.client, path, draft).status_code == 403
        for suffix in (
            "execute",
            "reconcile",
            "simulate/",
            "simulate/more",
            "simulates",
            "",
            uuid4().hex + "/repos/" + REPO + "/reconcile",
            uuid4().hex + "/stop",
            uuid4().hex + "/refresh-merge-status",
            uuid4().hex + "/terminate-partial",
            "bad/simulate",
        ):
            path = w.path + "/deliveries/" + suffix
            for method in ("POST", "PUT", "PATCH"):
                assert w.client.request(method, path, json={}).status_code == 403
        with w.admin.begin() as db:
            db.get(m.UserAccessRow, (OWNER, w.path.split("/")[-1])).revoked = True
        assert put(w.client, cases, edit).status_code == 403
        assert put(w.client, next_draft, draft).status_code == 403
        assert not w.server.writes


def age(w, *, invalid=False):
    with w.admin.begin() as db:
        run = db.get(m.TaskRunRow, w.run)
        task = db.get(m.TaskRow, run.task_id)
        project = db.get(m.ProjectRow, PROJECT)
        snap = run.workspace_snapshot
        issued = int(time.time()) - staging.TTL - 60
        tag = staging.tag(task, project, run, snap["heads"], issued)
        run.workspace_snapshot = dict(
            snap, staged=dict(issued=issued, tag=("0" * 64 if invalid else tag))
        )
    return issued


@pytest.mark.parametrize("mode", [None, "direct"])
def test_slow_owner_confirmation_resumes_to_simulation(home, monkeypatch, mode):
    with business(home, monkeypatch, fault=mode) as w:
        tree = submit(w)
        assert drive(w.node, w.run)
        issued = age(w)
        git_calls = w.server.calls.count(("POST", "Git"))
        w.post(*binding(w.get()), 202)
        dispatched(w, "DEVELOP")
        with w.factory() as db:
            r = db.get(m.TaskRunRow, w.run)
            assert r.workspace_snapshot["staged"]["issued"] > issued
        assert w.server.calls.count(("POST", "Git")) == git_calls
        assert drive(w.node, w.run) and drive(w.node, w.run)
        assert w.get("/execution")["phase"] == "WRITE_GRANT_MISSING"
        import m2
        from test_m2_runtime import answers

        old = age(w)

        def renew():
            return m2.operate(
                w.root,
                ["renew"],
                answers(
                    "synthetic",
                    ORG,
                    PROJECT,
                    w.path.split("/")[-1],
                    w.run,
                    OWNER,
                    "RENEW",
                ),
            )

        assert renew()
        with w.factory() as db:
            r = db.get(m.TaskRunRow, w.run)
            assert r.workspace_snapshot["staged"]["issued"] > old
        assert w.server.calls.count(("POST", "Git")) == git_calls
        w.step("repo-write-grants", repo_keys=[REPO], reason="approved")
        assert drive(w.node, w.run)
        assert lab.git(tree, "rev-parse", "HEAD") != w.server.initial[REPO]
        with pytest.raises(ValueError):
            renew()
        for _ in range(7):
            if w.get("/execution")["phase"] != "TEST":
                break
            assert drive(w.node, w.run)
        assert w.get("/execution")["phase"] == "REVIEW"
        assert drive(w.node, w.run) and w.get("/execution")["phase"] == "PREFLIGHT"
        plan = w.step("delivery-preflight")
        receipt = w.step(
            "deliveries/simulate",
            **{k: plan[k] for k in ("preflight_id", "decision_id", "binding_hash")},
        )
        assert (
            receipt["real_remote_writes"] == 0
            and receipt["can_enter_acceptance"] is False
        )
        assert not w.server.writes
        assert len(list((w.root / "run/engineer-sessions").iterdir())) == 3
        assert not list((w.root / "run").glob("direct-197-*"))


@pytest.fixture
def staging_case(server, monkeypatch):
    from m2_registry import definition

    config = server.setup(enabled=False)
    config["admission"].update(read_allowed=True, report=True)
    trust = server.root / "trust.json"
    private(trust, json.dumps({engine.NODE: dict(org_id=ORG, key=secrets.token_hex())}))
    monkeypatch.setenv("ORCHESTRAIL_NODE_TRUST_FILE", str(trust))
    adapter = gitlab.GenericGitLabAdapter(config)
    with adapter.http:
        project = definition(config, adapter)
        run = Stub(
            id=uuid4().hex,
            dispatch_mode="TEMPORAL",
            node_id=engine.NODE,
            task_id=uuid4().hex,
            revision_id=uuid4().hex,
            temporal_namespace="dedicated",
            status="PLANNING",
            workflow_id=None,
            workflow_exec_id=None,
            last_dispatched_at=None,
            approved_plan_id=None,
            workspace_snapshot=dict(binding=registry.binding(project)),
        )
        task = Stub(
            id=run.task_id,
            org_id=ORG,
            project_id=PROJECT,
            owner_user_id=OWNER,
            current_revision_id=run.revision_id,
            active_run_id=run.id,
        )
        revision = Stub(id=run.revision_id, task_id=task.id, delivery_mode="SIMULATION")
        db = Stub(info=dict(pilot=adapter))

        def stage():
            gitlab.stage_plan(db, task, project, run, revision)

        yield Stub(
            db=db,
            task=task,
            project=project,
            run=run,
            revision=revision,
            git=adapter,
            stage=stage,
            tree=git.location(lab.root(), run.id, REPO),
        )


def advance(server):
    repo = server.paths[REPO]
    # Advance only the disposable fixture's protected branch. Never push.
    old = server.initial[REPO]
    material = server.root / "advanced.txt"
    material.write_text("advanced version")
    blob = seed(repo, "hash-object", "-w", str(material))
    seed(repo, "read-tree", old)
    seed(repo, "update-index", "--add", "--cacheinfo", "100644", blob, "a.txt")
    new = seed(
        repo, "commit-tree", seed(repo, "write-tree"), "-p", old, "-m", "advanced"
    )
    seed(repo, "update-ref", "refs/heads/" + TARGETS[REPO], new, old)
    return new


def partial(case, monkeypatch):
    original = case.git.head
    calls = []

    def fault(*args):
        calls.append(1)
        if len(calls) == 2:
            raise ValueError
        return original(*args)

    with monkeypatch.context() as scoped:
        scoped.setattr(case.git, "head", fault)
        with pytest.raises(HTTPException):
            case.stage()
    assert (
        len(calls) == 2
        and case.tree.exists()
        and "staged" not in case.run.workspace_snapshot
    )


def test_partial_stage_authenticated_refresh(server, staging_case, monkeypatch):
    case = staging_case
    partial(case, monkeypatch)
    new = advance(server)
    count = len(server.calls)
    case.stage()
    assert ("POST", "Git") in server.calls[count:]
    assert not server.writes and server.authenticated == {REPO}
    assert lab.git(case.tree, "rev-parse", "HEAD") == new
    assert (case.tree / "a.txt").read_text() == "advanced version"
    assert not lab.git(case.tree, "remote") and not lab.git(
        case.tree, "branch", "--show-current"
    )
    staging.verify(case.task, case.project, case.run)


@pytest.mark.parametrize("mask", [0o022, 0o077, 0o000])
def test_device_challenge_modes_and_complete_pkce(home, monkeypatch, mask):
    from test_m2_policy import test_business_signature_pkce_and_tenant_claim as complete
    import device

    # Set a test-local process mask for the duration of this call only. Verify
    # the production implementation never changes it (including error paths).
    previous = os.umask(mask)
    try:
        real_begin = device.Device.begin

        def begin(self, *args):
            page = real_begin(self, *args)
            point = self.directory / "request"
            assert point.stat().st_mode & 0o777 == 0o600
            assert point.stat().st_nlink == 1
            return page

        monkeypatch.setattr(device.Device, "begin", begin)
        protected = home.ROOT / "untouched"
        private(protected, "original")
        (home.PRIVATE / "request").symlink_to(protected)
        complete(home, monkeypatch)
        assert protected.read_bytes() == b"original"
        assert not list(home.PRIVATE.glob(".request-*"))
    finally:
        assert os.umask(previous) == mask


def test_device_failed_atomic_replace(home, monkeypatch):
    from device import Device

    actor = Device(home.PRIVATE, "https://local.invalid")

    def broken(*args):
        raise OSError

    monkeypatch.setattr(Path, "replace", broken)
    with pytest.raises(OSError):
        actor.begin(secrets.token_urlsafe(), Stub(cookies={}))
    assert not actor.active and not list(home.PRIVATE.glob(".request-*"))
    assert not (home.PRIVATE / "request").exists()


@pytest.mark.parametrize(
    "kind",
    [
        "modified",
        "staged",
        "untracked",
        "ignored",
        "symbolic",
        "hardlink",
        "committed",
        "hidden",
        "active_branch",
        "wrong_parent",
        "missing_pending",
        "swapped_pending",
        "acknowledged",
        "already_sealed",
        "rebase",
        "head_link",
        "skip_worktree",
        "mirror_remote",
    ],
)
def test_retry_never_overwrites_owned_or_unknown_work(
    server, staging_case, monkeypatch, kind
):
    case = staging_case
    if kind == "already_sealed":
        case.stage()
    else:
        partial(case, monkeypatch)
    path = case.tree
    item = path / "a.txt"
    if kind in ("staged", "modified"):
        item.write_text("user edit")
        if kind == "staged":
            seed(path, "add", "a.txt")
    elif kind == "untracked":
        (path / "extra.txt").write_bytes(b"untracked")
    elif kind == "ignored":
        seed(path, "config", "core.excludesFile", str(server.root / "ignore"))
        (server.root / "ignore").write_text("extra.txt")
        (path / "extra.txt").write_bytes(b"extra")
    elif kind == "symbolic":
        item.unlink()
        item.symlink_to("keep.txt")
    elif kind == "hardlink":
        (server.root / "extra").hardlink_to(item)
    elif kind == "committed":
        seed(path, "commit", "--allow-empty", "-m", "local commit")
    elif kind == "hidden":
        seed(path, "update-index", "--assume-unchanged", "a.txt")
        item.write_text("hidden edit")
    elif kind == "rebase":
        (Path(seed(path, "rev-parse", "--absolute-git-dir")) / "rebase-merge").mkdir()
    elif kind == "head_link":
        pointer = Path(seed(path, "rev-parse", "--absolute-git-dir")) / "HEAD"
        saved = server.root / "head.original"
        pointer.rename(saved)
        pointer.symlink_to(saved)
    elif kind == "skip_worktree":
        seed(path, "update-index", "--skip-worktree", "a.txt")
        item.write_text("hidden edit")
    elif kind == "mirror_remote":
        seed(path, "remote", "add", "other", server.origin)
    elif kind == "active_branch":
        seed(path, "checkout", "-b", "other")
    elif kind == "wrong_parent":
        other = path.parent.with_name(uuid4().hex)
        other.mkdir(mode=0o700)
        path.rename(other / REPO)
        path.symlink_to(other / REPO)
    elif kind == "missing_pending":
        case.run.workspace_snapshot.pop("pending")
    elif kind == "swapped_pending":
        case.run.workspace_snapshot["pending"][0][REPO] = "1" * 40
    elif kind == "acknowledged":
        case.run.workflow_id = "run-" + case.run.id
    expected = item.read_bytes()
    # Git itself rejects a linked HEAD, so compare that file's bytes and
    # backlink directly without asking Git to follow the invalid pointer.
    ref = saved.read_bytes() if kind == "head_link" else seed(path, "rev-parse", "HEAD")
    advance(server)
    with pytest.raises(HTTPException):
        case.stage()
    assert item.read_bytes() == expected
    if kind == "head_link":
        assert (
            pointer.is_symlink()
            and pointer.readlink() == saved
            and saved.read_bytes() == ref
        )
    else:
        assert seed(path, "rev-parse", "HEAD") == ref
    assert not server.writes


def test_receipt_age_boundary_and_node_cannot_renew(staging_case, monkeypatch):
    case = staging_case
    case.stage()
    stamp = case.run.workspace_snapshot["staged"]["issued"]
    monkeypatch.setattr(staging, "time", Stub(time=lambda: stamp + staging.TTL))
    staging.verify(case.task, case.project, case.run)
    for now in (stamp - 1, stamp + staging.TTL + 0.01):
        monkeypatch.setattr(staging, "time", Stub(time=lambda: now))
        with pytest.raises(HTTPException):
            staging.verify(case.task, case.project, case.run)
        with pytest.raises(HTTPException):
            staging.renew(
                Stub(info={"scope": Stub(role="node")}),
                case.task,
                case.project,
                case.run,
                case.revision,
                "DEVELOP",
            )
        assert case.run.workspace_snapshot["staged"]["issued"] == stamp


def test_renewal_cannot_repair_tampering_or_revoke(home, monkeypatch):
    import m2_runtime
    from m2_engineer import authorize
    from test_m2_runtime import answers

    with business(home, monkeypatch) as w:
        tree = submit(w)
        before = w.server.calls.count(("POST", "Git"))
        with w.factory() as db:
            scope = m2_runtime.Scope(w.root, "relay")
            db.info["scope"] = scope
            r = db.get(m.TaskRunRow, w.run)
            p = db.get(m.ProjectRow, PROJECT)
            t = db.get(m.TaskRow, r.task_id)
            v = db.get(m.TaskRevisionRow, r.revision_id)
            now = int(time.time())
            old = now - staging.TTL - 1
            snap = r.workspace_snapshot
            tag = staging.tag(t, p, r, snap["heads"], old)
            valid = dict(snap, staged=dict(issued=old, tag=tag))

            def refuse(state):
                r.workspace_snapshot = state
                with pytest.raises(HTTPException):
                    staging.renew(db, t, p, r, v, "PLAN")
                assert r.workspace_snapshot == state

            refuse({k: x for k, x in snap.items() if k != "staged"})
            refuse(dict(valid, staged=dict(issued=old, tag="0" * 64)))
            refuse(dict(valid, heads={REPO: "0" * 40}))
            refuse(dict(valid, binding="other"))
            refuse(
                dict(
                    valid,
                    staged=dict(
                        issued=now + 60,
                        tag=staging.tag(t, p, r, snap["heads"], now + 60),
                    ),
                )
            )
            t.active_run_id = uuid4().hex
            refuse(valid)
            t.active_run_id = w.run
            item = tree / "a.txt"
            data = item.read_bytes()
            item.write_text("pending changes")
            refuse(valid)
            item.write_bytes(data)
            seed(tree, "commit", "--allow-empty", "-m", "local")
            refuse(valid)
            seed(tree, "checkout", "--detach", snap["heads"][REPO])
            assert authorize(w.root, None, answers(w.run, "REVOKE"), revoke=True)
            refuse(valid)
            db.rollback()
        assert w.server.calls.count(("POST", "Git")) == before and not w.server.writes


def test_isolated_provider_requires_exact_install_and_identity(home, monkeypatch):
    import engineer197
    from m2_engineer import Business, FLAG

    with business(home, monkeypatch) as w:
        submit(w)
        cli = w.root / "fixture-cli"
        import hashlib

        monkeypatch.setattr(engineer197, "ACCOUNT", w.root)
        monkeypatch.setattr(engineer197, "APP", w.root)
        monkeypatch.setattr(engineer197, "CLI", cli)
        monkeypatch.setattr(
            engineer197, "CLI_SHA", hashlib.sha256(cli.read_bytes()).hexdigest()
        )
        instance = Business(w.root, factory=w.factory)

        def probe():
            return instance.provider(time.monotonic() + 10, lambda: True)

        assert probe() == instance.transport
        with monkeypatch.context() as scoped:
            scoped.setattr(engineer197, "CLI_SHA", "0" * 64)
            with pytest.raises(ValueError):
                probe()
        auth = w.root / "model-m2" / ORG / OWNER / "data/engineer/auth.json"
        auth.rename(auth.with_suffix(".old"))
        with pytest.raises((ValueError, OSError)):
            probe()
        auth.with_suffix(".old").rename(auth)
        private(w.root / "run" / FLAG, "{}")
        with pytest.raises((ValueError, KeyError)):
            probe()
        with pytest.raises((ValueError, KeyError)):
            Business(w.root)
        assert not w.server.writes


def test_direct_preflight_and_revocation(home, monkeypatch):
    import engineer197
    import m2
    import m2_engineer as gate
    from test_m2_runtime import answers, enable_direct

    with business(home, monkeypatch, fault="direct") as w:
        flag = w.root / "run" / gate.FLAG
        assert flag.stat().st_mode & 0o777 == 0o600
        assert not (w.root / "model-m2").exists()
        submit(w)
        original = gate.Business(w.root, factory=w.factory)

        def probe(instance=original):
            return instance.provider(time.monotonic() + 12, lambda: True)

        assert probe() == original.transport
        assert not list((w.root / "run").glob("direct-197-*"))

        def blocked(instance=original):
            with pytest.raises((KeyError, ValueError, OSError)):
                probe(instance)

        def disable():
            assert m2.operate(w.root, ["disable-direct"], answers("REVOKE"))

        signed_out = engineer197.ACCOUNT / "signed-out"
        signed_out.touch()
        blocked()
        signed_out.unlink()
        cli = engineer197.CLI
        with monkeypatch.context() as scoped:
            scoped.setattr(engineer197, "CLI", cli.with_suffix(".missing"))
            blocked()
        with pytest.raises(FileExistsError):
            enable_direct(w.root)
        assert probe() == original.transport
        grant = w.root / "run/engineer-grants" / w.run
        record = json.loads(grant.read_bytes())
        for delta in (
            dict(mode=gate.ISOLATED),
            dict(login=[]),
            dict(stages=[]),
            dict(serial="x"),
            dict(project="mall-core"),
            dict(repositories=["other"]),
            dict(owner="not-owner"),
            dict(expires=record["issued"]),
            dict(budget="0"),
            dict(org="other"),
        ):
            grant.write_text(json.dumps(record | delta))
            blocked()
        grant.write_text(json.dumps(record))
        auth = engineer197.ACCOUNT / ".local/share/engineer/auth.json"
        old = auth.with_suffix(".old")
        auth.rename(old)
        blocked()
        auth.symlink_to(old)
        blocked()
        auth.unlink()
        auth.hardlink_to(old)
        blocked()
        auth.unlink()
        private(auth, "{}")
        blocked()
        disabled_scope = json.loads(flag.read_bytes())
        disable()
        blocked()
        blocked(gate.Business(w.root, factory=w.factory))
        assert enable_direct(w.root)
        assert json.loads(flag.read_bytes())["serial"] != disabled_scope["serial"]
        blocked()
        blocked(gate.Business(w.root, factory=w.factory))
        assert m2.operate(w.root, ["revoke"], answers(w.run, "REVOKE"))
        blocked()
        signed_out.touch()
        with pytest.raises(ValueError):
            m2.operate(
                w.root,
                ["grant"],
                answers(
                    "synthetic",
                    w.run,
                    record["task"],
                    PROJECT,
                    ORG,
                    OWNER,
                    record["revision"],
                    engine.NODE,
                    "v1",
                    REPO,
                    "PLAN DEV REVIEW",
                    "3",
                    "3600",
                    "SIMULATION",
                ),
            )
        assert not grant.exists()
        assert drive(w.node, w.run)
        assert not (w.root / "run/engineer-sessions").exists()
        assert not w.server.writes


@pytest.mark.parametrize(
    "fault",
    [
        "symlink",
        "hardlink",
        "permission",
        "owner",
        "decision",
        "mode",
        "real",
        "model",
        "duplicate",
        "incomplete",
        "directory",
    ],
)
def test_direct_approval_fails_closed(home, monkeypatch, fault):
    import m2_engineer as gate

    path = home.ROOT / "run" / gate.FLAG
    data = dict(
        decision="e1746",
        mode=gate.DIRECT,
        delivery="SIMULATION",
        model=gate.engineer.MODEL,
        serial=secrets.token_hex(16),
        org=ORG,
        project=PROJECT,
        owner=OWNER,
        repository=REPO,
        node=engine.NODE,
        policy="v1",
        binding="binding",
        principal="principal",
        login=[1, 2, 3, 4],
    )
    private(path, json.dumps(data))
    assert gate.approval(home.ROOT)[0] == data
    if fault in ("symlink", "hardlink"):
        other = path.with_suffix(".other")
        path.rename(other)
        if fault == "symlink":
            path.symlink_to(other)
        else:
            path.hardlink_to(other)
    elif fault == "permission":
        path.chmod(0o644)
    elif fault == "directory":
        path.unlink()
        path.mkdir(mode=0o700)
    elif fault == "owner":
        uid = os.getuid()
        monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    elif fault == "duplicate":
        path.write_text('{"mode":"fake",' + json.dumps(data)[1:])
    elif fault == "incomplete":
        path.write_text("{}")
    else:
        path.write_text(
            json.dumps(data | {("delivery" if fault == "real" else fault): "REAL"})
        )
    with pytest.raises((KeyError, ValueError, OSError)):
        gate.Business(home.ROOT)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://192.0.2.1/api/v1",
        "http://192.0.2.1:81/api/v1",
        "http://192.0.2.2:80/api/v1",
        "http://127.0.0.1:80/api/v1",
        "http://192.0.2.1:80/api/v1?test",
        "https://other.invalid",
        "http://192.0.2.1:80/api/v1#other",
        "http://someone@192.0.2.1:80/api/v1",
    ],
)
def test_direct_does_not_enable_generic_http(home, monkeypatch, endpoint):
    import hashlib
    import model_http197
    from m2_engineer import direct_config

    monkeypatch.setattr(
        model_http197, "AUTHORITY", hashlib.sha256(b"192.0.2.1:80").hexdigest()
    )
    provider = dict(options=dict(baseURL=endpoint), models={"text-model": {}})
    config = dict(provider=dict(engineer=provider))
    with pytest.raises(ValueError):
        direct_config(config)
    good = "http://192.0.2.1:80/api/v1"
    provider["options"]["baseURL"] = good
    direct_config(config)
    with pytest.raises(ValueError):
        model_http197.fixed_host(good)
    provider["models"]["text-model"] = {"options": {"url": endpoint}}
    with pytest.raises(ValueError):
        direct_config(config)


@pytest.mark.parametrize(
    "operation,path,content",
    [
        ("MODIFY", "absent", "other"),
        ("MODIFY", "existing", "same"),
        ("MODIFY", "partial", "other"),
        ("DELETE", "absent", None),
        ("DELETE", "partial", None),
        ("CREATE", "existing", "other"),
        ("CREATE", "added", ""),
    ],
)
def test_direct_proposal_bound_to_file_inventory(home, operation, path, content):
    from m2_engineer import proposal

    context = dict(
        files={
            REPO: dict(
                entries=[
                    dict(path="existing.txt", truncated=False, content="same"),
                    dict(path="partial.txt", truncated=True, content="first"),
                ]
            )
        }
    )
    patch = dict(
        repo_key=REPO, operation=operation, path=path + ".txt", content=content
    )
    with pytest.raises(ValueError):
        proposal(context, dict(files=[patch]))


def test_direct_multifile_shape_and_scope(home):
    from m2_engineer import proposal

    context = dict(
        files={
            REPO: dict(
                entries=[dict(path="existing.txt", truncated=False, content="base")]
            )
        }
    )
    change = dict(
        repo_key=REPO, path="existing.txt", operation="MODIFY", content="edit"
    )
    create = dict(repo_key=REPO, path="new.txt", operation="CREATE", content="added")
    proposal(context, dict(files=[change, create]))
    for patches in (
        [],
        [change, create, create],
        [create, create | dict(path="NEW.txt")],
        [change, create | dict(repo_key="other")],
        [change, create | dict(path="../outside.txt")],
        [change, create | dict(operation="unknown")],
        [change, create | dict(extra="extra")],
        [change, create | dict(operation="DELETE")],
        [change, create | dict(content=None)],
    ):
        with pytest.raises(ValueError):
            proposal(context, dict(files=patches))


def test_direct_revoke_during_child_aborts_without_retry(home, monkeypatch):
    import m2
    from test_m2_runtime import answers
    from threading import Thread

    with business(home, monkeypatch, fault="direct") as w:
        submit(w)
        root = w.root
        request = root / "account/hold"
        launched = root / "account/launched"
        request.touch()
        done = []

        def stop():
            for _ in range(300):
                if launched.is_file():
                    done.append(m2.operate(root, ["disable-direct"], answers("REVOKE")))
                    break
                time.sleep(0.05)

        thread = Thread(target=stop)
        thread.start()
        try:
            assert drive(w.node, w.run)
        finally:
            thread.join(16)
        assert not thread.is_alive() and done == [True]
        assert not (root / "run/engineer-sessions").exists()
        assert not list((root / "run").glob("direct-197-*"))
        with w.factory() as db:
            run = db.get(m.TaskRunRow, w.run)
            assert db.get(m.TaskRow, run.task_id).stage_label == "AI_RETRYABLE_BLOCKED"
        assert not w.server.writes
