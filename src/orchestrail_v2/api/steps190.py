"""One exact owner action at a time. Only attached by the isolated receipt portal."""

from sqlalchemy import select
from ..persistence import models as m
from . import drill190, ledger
from .receipt190 import arm, ReceiptGuard
from .plans import invalid

TARGET = "g3-190-2471-receipt"
KEYS = sorted(drill190.REPOS)


class Steps:
    def __init__(self, factory):
        self.factory = factory
        self.preflight = None

    def remember(self, result):
        self.preflight = result if result.get("ready") is True else None

    def current(self, db, t):
        git = db.info["pilot"]
        scope = drill190.isolated(self.factory)
        if not scope or (scope.task, scope.revision, scope.run, scope.target) != (
            t.id,
            t.current_revision_id,
            t.active_run_id,
            TARGET,
        ):
            invalid()
        r = db.get(m.TaskRunRow, scope.run)
        if not r or r.task_id != t.id or r.revision_id != scope.revision:
            invalid()
        root = "/v2/tasks/" + t.id + "/"
        version = dict(expected_state_version=t.state_version)
        facts = dict(
            task=t.id,
            run=r.id,
            revision=r.revision_id,
            target=TARGET,
            phase=t.stage_label,
        )

        def action(label, path, **data):
            return dict(label=label, path=path, body=dict(version, **data), facts=facts)

        decisions = db.scalars(
            select(m.DecisionRow).filter_by(run_id=r.id, status="OPEN")
        ).all()
        if len(decisions) > 1:
            invalid()
        d = decisions[0] if decisions else None

        def resolve(label, kind, verb, payload):
            if not d or (
                d.decision_type,
                d.task_id,
                d.revision_id,
                d.owner_user_id,
            ) != (kind, t.id, r.revision_id, "wang"):
                invalid()
            return action(
                label,
                "/v2/decisions/" + d.id + "/resolve",
                expected_todo_version=d.todo_version,
                action=verb,
                payload=payload,
            )

        x = db.get(m.Execution, r.id)
        if getattr(git, "live", False) and (not x or x.phase == "WRITE_GRANT_MISSING"):
            from .tasks import repos

            baselines = repos(db.get(m.ProjectRow, t.project_id))
            for key in KEYS:
                git.credentials(key, "wang")
                if git.head(r.id, key, TARGET) != baselines[key]:
                    invalid()
        if d and d.decision_type == "PLAN_CONFIRM":
            plan = db.get(m.PlanVersionRow, d.target_ref)
            if (
                not plan
                or plan.run_id != r.id
                or plan.snapshot["confirmed_repos"] != KEYS
                or plan.content_hash != d.binding_hash
            ):
                invalid()
            facts.update(
                plan=plan.snapshot["plan"], testcases=plan.snapshot["testcases"]
            )
            return resolve(
                "本人确认方案、用例与双仓基线",
                "PLAN_CONFIRM",
                "CONFIRM",
                dict(
                    plan_version_id=plan.id,
                    confirmed_repos=KEYS,
                    repo_baselines=plan.repo_baselines_json,
                    testcase_digest=plan.testcase_artifact_ref,
                ),
            )
        if not x:
            return dict(facts=facts)
        scope.check(t, r, x.data["keys"])
        if x.data.get("drill_target") != TARGET:
            invalid()
        facts.update(
            phase=x.phase, commits=x.data.get("commits"), heads=x.data.get("heads")
        )
        if x.phase == "WRITE_GRANT_MISSING":
            return action(
                "仅授权本版双仓工作区改码",
                root + "repo-write-grants",
                repo_keys=KEYS,
                reason="本人授权事项 190 双仓演练",
            )
        if x.phase == "PREFLIGHT":
            report = x.data["reports"][-1]
            review = x.data["reviews"][-1]
            facts.update(
                tested=report["tested_commits_map"],
                test_result=report["outcome_category"],
                criteria=[a["ac_id"] for a in report["ac_results"]],
                reviewed=review["reviewed_commits_map"],
                review=review["verdict"],
                checks=x.data["optional_checks"],
            )
            p = self.preflight
            if not p or not d or p["decision_id"] != d.id:
                return action("执行预检，核对后再批准", root + "delivery-preflight")
            rows = p["repositories"]
            if (
                (p["task_id"], p["revision_id"], p["run_id"])
                != (t.id, r.revision_id, r.id)
                or p["binding_hash"] != d.binding_hash
                or p["preflight_id"] != d.target_ref
                or sorted(a["repo_key"] for a in rows) != KEYS
                or any(
                    a["target_branch"] != TARGET
                    or a["tested_commit"] != x.data["commits"][a["repo_key"]]
                    or a["frozen_target_head"] != x.data["heads"][a["repo_key"]]
                    or a["source_branch"] != "orchestrail/" + r.id + "-1"
                    for a in rows
                )
            ):
                invalid()
            facts.update(preflight=p)
            if getattr(git, "live", False) and x.data["heads"] != x.data["baselines"]:
                invalid()
            return resolve(
                "本人批准此版整单交付，不合并",
                "DELIVERY_CONFIRM_REAL",
                "CONFIRM_REAL_DELIVERY",
                dict(preflight_id=d.target_ref, binding_hash=d.binding_hash),
            )
        if x.phase not in ("DELIVERING", "WAITING_ACCEPTANCE"):
            return dict(facts=facts)
        delivery = db.get(m.DeliveryRow, x.data["delivery"])
        ledger.check_scope(db, git, delivery)
        dec = db.get(m.DecisionRow, delivery.decision_id)
        rows = ledger.rows(db, delivery)
        facts.update(
            delivery=delivery.id,
            status=delivery.status,
            plan=delivery.context["plan"],
            expires=dec.expires_at.isoformat(),
            binding=delivery.binding_hash,
        )
        if delivery.status == "PAUSED_WRITE_UNKNOWN":
            unknown = [a.repo_key for a in rows if a.repo_status in ledger.UNKNOWN]
            if unknown != ["shop-web"]:
                return dict(facts=facts)
            return action(
                "写入锁定，仅对账 shop-web（外部 GET）",
                root + "deliveries/" + delivery.id + "/repos/shop-web/reconcile",
            )
        if delivery.status == "APPROVED_PENDING_EXEC":
            if any(
                a.tested_commit != x.data["commits"][a.repo_key]
                or a.target_head != x.data["heads"][a.repo_key]
                for a in rows
            ):
                invalid()
            return action(
                "执行重新批准的双仓更新"
                if x.data.get("prior_delivery")
                else "执行本次批准，首轮仅丢一次回执",
                root + "deliveries/execute",
                decision_id=dec.id,
                preflight_id=dec.target_ref,
                binding_hash=dec.binding_hash,
            )
        if (
            delivery.status == "ALL_VERIFIED"
            and x.phase == "WAITING_ACCEPTANCE"
            and not x.data.get("prior_delivery")
        ):
            if (
                not d
                or d.target_ref != delivery.id
                or not delivery.can_enter_acceptance
            ):
                invalid()
            return resolve(
                "本人按合成用例退回一次，不代验收",
                "ACCEPTANCE_DECIDE",
                "REJECT_RETURN",
                dict(
                    failed_ac_ids=["A1"],
                    repro_steps="演练第二页订单",
                    actual_behavior="未展示",
                    expected_behavior="展示已支付",
                    updated_testcases=[
                        dict(
                            id="extra",
                            ac_id="A1",
                            title="第二页",
                            steps=["查询第二页"],
                            expected_result="展示已支付",
                        )
                    ],
                ),
            )
        return dict(facts=facts)

    def prepare_execution(self, step):
        git = self.factory.kw["info"]["pilot"]
        delivery = step["facts"]["delivery"]
        if not isinstance(git.perform, ReceiptGuard) or git.perform.ids[-1] != delivery:
            arm(self.factory, delivery)
