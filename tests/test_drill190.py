"""Only disposable TestClient DBs, local bare Git and the in-process GitLab fixture."""

import json
from datetime import timedelta, datetime
from dataclasses import replace
import pytest
from sqlalchemy import select
from fastapi import HTTPException
from orchestrail_v2.api import engine, lab, ledger
from orchestrail_v2.api.drill190 import Scope, FIRST, REPOS, submitted
from orchestrail_v2.persistence import models as m
from test_wave3_delivery import (
    Pilot,
    advance,
    refs,
    writes,
    isolated as isolated,
    api as fixture,
)
from test_wave1 import binding, create, send, detail, SUBMIT
from orchestrail_v2.api.receipt190 import arm

api = fixture


@pytest.fixture(autouse=True)
def empty_tasks(monkeypatch):
    from orchestrail_v2.api import app
    from orchestrail_v2.persistence.seed import seed_v2_1_demo_data

    monkeypatch.setattr(
        app,
        "seed_v2_1_demo_data",
        lambda db: seed_v2_1_demo_data(db, projects_only=True),
    )


class Drill(Pilot):
    def __init__(self, c, mp, case):
        self.c = c
        self.factory = c.app.state.session_factory
        self.git = c.app.state.pilot
        assert c.app.state.sandbox and type(self.git).__name__ == "LocalGitLab"
        assert not getattr(self.git, "live", False)
        target = "g3-190-2471-" + case
        root = lab.root() / target
        mp.setenv("ORCHESTRAIL_LAB", str(root))
        mp.setenv("ORCHESTRAIL_TEMPORAL_TASK_QUEUE", target)
        self.git.root = lab.root() / "private-remotes"
        self.git.root.mkdir(mode=0o700)
        mp.setattr(engine, "NODE", target)
        with self.factory.begin() as db:
            p = db.get(m.ProjectRow, "mall-core")
            repos = json.loads(p.repos_json)
            for item in repos:
                if item["repo_key"] in REPOS:
                    item.update(node=target, target_branch=target)
            p.repos_json = json.dumps(repos)
        with self.factory.begin() as db:
            assert not db.scalar(select(m.TaskRow.id).limit(1))
        assert submitted(self.factory, target) is None
        self.path = create(c, title="mn01 G3 190-2471")
        start = send(
            c, self.path + "/revisions", dict(SUBMIT, delivery_mode="REAL"), status=202
        )
        self.id = start["run_id"]
        s = self.scope = Scope(
            start["task_id"], start["revision_id"], self.id, "g3-190-2471-" + case
        )
        assert submitted(self.factory, target) == s
        self.tick()
        send(c, *binding(detail(c, self.path)), status=202)
        self.tick(2)
        assert self.view()["phase"] == "WRITE_GRANT_MISSING"
        self.post("repo-write-grants", repo_keys=list(lab.FILES), reason="synthetic")
        self.tick()
        assert self.view()["phase"] == "TEST"
        self.original = {}
        with self.factory() as db:
            heads = db.get(m.Execution, self.id).data["heads"]
        for key, head in heads.items():
            self.git.seed(self.id, key, head)
            path = self.git.bare(self.id, key)
            lab.git(path, "branch", s.target, head)
            lab.git(path, "branch", "prior-reserved", head)
            first = dict(
                iid=1,
                state="opened",
                source_branch="prior-reserved",
                target_branch="main",
                sha=head,
            )
            (path / "mrs.json").write_text(json.dumps([first]))
            self.original[key] = (head, first)
        self.tick(2)
        self.plan = self.post("delivery-preflight")
        assert self.plan["ready"]
        assert all(
            p["target_branch"] == s.target
            and p["frozen_target_head"] == heads[p["repo_key"]]
            for p in self.plan["repositories"]
        )

    def counts(self):
        with self.factory() as db:
            rows = db.scalars(
                select(m.DeliveryAttemptRow)
                .join(m.DeliveryRepoRow)
                .filter(m.DeliveryRepoRow.task_id == self.scope.task)
            ).all()
            obs = db.scalars(
                select(m.DeliveryObservationRow).where(
                    m.DeliveryObservationRow.attempt_id.in_([x.id for x in rows])
                )
            ).all()
            return (
                len(self.git.pushes),
                len(writes(self)),
                len(rows),
                len({x.effect_key for x in rows}),
                len(obs),
            )

    def verify(self, scenario=None):
        for k, (head, first) in self.original.items():
            path = self.git.bare(self.id, k)
            assert (
                lab.git(path, "rev-parse", "main")
                == lab.git(path, "rev-parse", "prior-reserved")
                == head
            )
            assert lab.git(lab.tree(self.id, k), "rev-parse", "main") == head
            items = json.loads((path / "mrs.json").read_text())
            assert items[0] == first and all(
                i["target_branch"] == self.scope.target for i in items[1:]
            )
        print(
            "EVIDENCE",
            json.dumps(
                dict(
                    scenario=scenario or self.scope.target.split("-")[-1],
                    task=self.scope.task,
                    run=self.id,
                    target=self.scope.target,
                    db=self.factory.kw["bind"].dialect.name,
                    counts=self.counts(),
                    methods=writes(self),
                    refs={
                        k: dict(
                            main=head,
                            target=lab.git(
                                self.git.bare(self.id, k),
                                "rev-parse",
                                self.scope.target,
                            ),
                            source=[
                                (
                                    i["iid"],
                                    i["state"],
                                    lab.git(
                                        self.git.bare(self.id, k),
                                        "rev-parse",
                                        i["source_branch"],
                                    ),
                                )
                                for i in json.loads(
                                    (self.git.bare(self.id, k) / "mrs.json").read_text()
                                )[1:]
                            ],
                        )
                        for k, (head, _) in self.original.items()
                    },
                )
            ),
        )
        print(
            "G3",
            self.scope.target,
            self.scope.task,
            self.counts(),
            self.factory.kw["bind"].dialect.name,
        )


def test_lost(api, monkeypatch):
    a = Drill(api, monkeypatch, "receipt")
    with pytest.raises(ValueError):
        arm(a.factory, "f" * 32)
    d = a.approve()["delivery_id"]
    assert a.execute(409)["error"]["code"] == "APPROVAL_BINDING_INVALIDATED"
    loss = arm(a.factory, d)
    with pytest.raises(ValueError):
        arm(a.factory, d)
    assert a.counts() == (0, 0, 0, 0, 0)
    assert a.execute(422)["error"]["code"] == "DELIVERY_RESULT_UNKNOWN"
    assert loss.lost == 1 and a.counts() == (2, 2, 4, 4, 3)
    before = refs(a)
    assert a.execute(409)["error"]["code"] == "PARTIAL_DELIVERY_UNRECONCILED"
    assert a.counts() == (2, 2, 4, 4, 3)
    with a.factory() as db:
        current = db.get(m.DeliveryRow, d)
        row = ledger.rows(db, current)[1]
        assert (
            row.repo_status == "WRITE_UNKNOWN"
            and current.status == "PAUSED_WRITE_UNKNOWN"
        )
        assert ledger.attempt(db, row, "MR").attempt_status == "UNKNOWN"
    offset = len(a.git.requests)
    result = a.post(a.prefix + "repos/shop-web/reconcile")
    assert (
        result["reconcile_outcome"] == "MR_VERIFIED" and result["can_enter_acceptance"]
    )
    calls = a.git.requests[offset:]
    assert calls and all(method == "GET" for _, method, _ in calls)
    assert a.counts() == (2, 2, 4, 4, 5) and refs(a) == before
    with a.factory() as db:
        at = ledger.attempt(db, ledger.rows(db, db.get(m.DeliveryRow, d))[1], "MR")
        assert set(
            db.scalars(
                select(m.DeliveryObservationRow.merge_state).filter_by(attempt_id=at.id)
            )
        ) == {"OPENED", "MR_VERIFIED"}
        assert at.attempt_status == "MR_VERIFIED"
    print("GET-only", len(calls))
    a.verify()


@pytest.mark.parametrize("case", ["merged", "closed", "external"])
def test_previous(api, monkeypatch, case):
    a = Drill(api, monkeypatch, case)
    a.approve()
    result = a.execute()
    assert a.counts() == (2, 2, 4, 4, 4)
    path = a.git.bare(a.id, "shop-web")
    store = path / "mrs.json"
    items = json.loads(store.read_text())
    assert items[1]["iid"] == 2
    items[1]["state"] = "merged" if case == "merged" else "closed"
    store.write_text(json.dumps(items))
    if case == "merged":
        lab.git(
            path,
            "update-ref",
            "refs/heads/" + a.scope.target,
            items[1]["sha"],
            a.original["shop-web"][0],
        )
    w = a.workspace()
    a.decide(
        w["acceptance_decision_id"],
        "REJECT_RETURN",
        payload=dict(
            failed_ac_ids=["A1"],
            repro_steps="second page",
            actual_behavior="missing",
            expected_behavior="paid",
            updated_testcases=[
                dict(
                    id="extra",
                    ac_id="A1",
                    title="page",
                    steps=["search"],
                    expected_result="paid",
                )
            ],
        ),
    )
    a.tick(3)
    if case == "external":
        advance(
            a.git.bare(a.id, "order-api"), result["repositories"][0]["source_branch"]
        )
    before = refs(a)
    a.plan = a.post("delivery-preflight")
    if case == "external":
        assert a.plan["blocking_items"] == ["PREVIOUS_MR_EXTERNAL_COMMITS"]
        assert (
            not a.plan["decision_id"]
            and refs(a) == before
            and a.counts() == (2, 2, 4, 4, 4)
        )
    else:
        rows = a.plan["repositories"]
        assert [r["re_delivery_branch"] for r in rows] == [
            "UPDATE_OPEN_MR",
            "CREATE_AFTER_" + case.upper(),
        ]
        assert all(r["target_branch"] == a.scope.target for r in rows)
        assert rows[1]["frozen_target_head"] == lab.git(
            path, "rev-parse", a.scope.target
        )
        a.approve()
        assert [r["mr_ref"] for r in a.execute()["repositories"]] == ["!2", "!3"]
        assert writes(a)[-2:] == [("order-api", "PUT"), ("shop-web", "POST")]
        assert a.counts() == (4, 4, 8, 8, 8)
    a.verify()


@pytest.mark.parametrize("case", ["expiry", "advance"])
def test_denied(api, monkeypatch, case):
    a = Drill(api, monkeypatch, case)
    decision = a.approve()
    if case == "expiry":
        future = datetime.fromisoformat(decision["approved_at"]) + timedelta(days=1)
        monkeypatch.setattr(m, "utcnow", lambda: future)
        code = "APPROVAL_EXPIRED_24H"
    else:
        advance(a.git.bare(a.id, "order-api"), a.scope.target)
        code = "TARGET_BRANCH_ADVANCED"
    before = refs(a)
    assert a.execute(409)["error"]["code"] == code
    assert a.counts() == (0, 0, 0, 0, 0) and refs(a) == before
    a.verify()


def test_invalid_scope(api, monkeypatch):
    a = Drill(api, monkeypatch, "advance")
    for value in FIRST:
        with pytest.raises(ValueError):
            replace(a.scope, task=value)
    for value in ("main", "", "g3-190-2471-other"):
        with pytest.raises(ValueError):
            replace(a.scope, target=value)
    d = a.approve()["delivery_id"]
    with a.factory() as db:
        delivery = db.get(m.DeliveryRow, d)
        row = ledger.rows(db, delivery)[0]
        for k, v in (
            ("target_branch", "main"),
            ("target_head", None),
            ("task_id", "f" * 32),
            ("mr_ref", "!1"),
        ):
            old = getattr(row, k)
            setattr(row, k, v)
            with pytest.raises(HTTPException):
                ledger.request(a.git, delivery, row)
            setattr(row, k, old)
    other = create(api, title="other")
    extra = send(api, other + "/revisions", SUBMIT, status=202)
    with a.factory() as db:
        command = db.scalar(select(m.OutboxRow.id).filter_by(run_id=extra["run_id"]))
    assert command and dict(command=command) not in engine.pending(a.factory)
    engine.advance(a.factory, dict(command=command))
    with a.factory() as db:
        assert db.get(m.OutboxRow, command).dispatch_status == "PENDING"
    with monkeypatch.context() as mp:
        mp.setenv("ORCHESTRAIL_TEMPORAL_TASK_QUEUE", "ordinary")
        with pytest.raises(HTTPException):
            engine.pending(a.factory)
    with monkeypatch.context() as mp:
        mp.delattr(a.git, "drill190")
        with pytest.raises(HTTPException):
            engine.pending(a.factory)
    with a.factory.begin() as db:
        row = ledger.rows(db, db.get(m.DeliveryRow, d))[0]
        original = row.target_head
        row.target_head = "f" * 40
    assert a.execute(409)["error"]["code"] == "APPROVAL_BINDING_INVALIDATED"
    with a.factory.begin() as db:
        ledger.rows(db, db.get(m.DeliveryRow, d))[0].target_head = original
    a.git.drill190 = replace(a.scope, task="f" * 32)
    assert a.execute(409)["error"]["code"] == "APPROVAL_BINDING_INVALIDATED"
    assert a.counts() == (0, 0, 0, 0, 0)
    a.verify("binding-invalid")
