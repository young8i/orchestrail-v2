import { useEffect, useMemo, useState } from 'react';
import type { OpenDecision, TaskDetailCore, TaskRevisionDetail, TaskRunDetail } from '../api/types';
import type {
  PlanTestcaseItem,
  PlanVersionDetail,
  StepsSupplementRequest,
  UpdatePlanTestcasesRequest,
} from '../api/writeTypes';
import { AIPlanMetaStrip } from './AIMetadataStrips';
import { LockIcon } from './Icons';
import { PlanDiffPanel } from './PlanDiffPanel';
import { PlanRepoBaselineTable } from './PlanRepoBaselineTable';
import { TestcaseCardItem } from './TestcaseCardItem';

export interface PlanAndTestcaseEditorProps {
  task: TaskDetailCore;
  revision: TaskRevisionDetail | null;
  runs: TaskRunDetail[];
  decision: OpenDecision | null;
  plans: PlanVersionDetail[];
  availableActions: string[];
  connectionLocked: boolean;
  isViewingHistory: boolean;
  writeBusy: boolean;
  onSaveTestcases: (planId: string, body: UpdatePlanTestcasesRequest) => Promise<void>;
  onSubmitStepsSupplement: (planId: string, body: StepsSupplementRequest) => Promise<void>;
}

export function PlanAndTestcaseEditor({
  task,
  revision,
  runs,
  decision,
  plans,
  availableActions,
  connectionLocked,
  isViewingHistory,
  writeBusy,
  onSaveTestcases,
  onSubmitStepsSupplement,
}: PlanAndTestcaseEditorProps) {
  const sortedPlans = useMemo(() => [...plans].sort((a, b) => b.plan_no - a.plan_no), [plans]);
  const latestPlan = sortedPlans[0] ?? null;
  const previousPlan = sortedPlans[1] ?? null;

  const activeRun = useMemo(
    () => runs.find((r) => r.id === task.active_run_id) ?? runs[0] ?? null,
    [runs, task.active_run_id],
  );
  const approvedPlanId = activeRun?.approved_plan_id ?? null;

  const [selectedPlanId, setSelectedPlanId] = useState<string>(latestPlan?.plan_version_id ?? '');
  const [showDiff, setShowDiff] = useState(false);
  const [supplementMode, setSupplementMode] = useState(false);
  const [supplementReason, setSupplementReason] = useState('');
  const [draftPlanText, setDraftPlanText] = useState(latestPlan?.plan ?? '');
  const [draftTestcases, setDraftTestcases] = useState<PlanTestcaseItem[]>(
    latestPlan?.testcases ?? [],
  );
  const [dirtyTestcases, setDirtyTestcases] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (latestPlan) {
      setSelectedPlanId(latestPlan.plan_version_id);
      setDraftPlanText(latestPlan.plan);
      setDraftTestcases(latestPlan.testcases);
      setDirtyTestcases(false);
    }
  }, [latestPlan]);

  const activePlan =
    sortedPlans.find((p) => p.plan_version_id === selectedPlanId) ?? latestPlan;
  const isViewingOldPlan = Boolean(
    activePlan && latestPlan && activePlan.plan_version_id !== latestPlan.plan_version_id,
  );
  const canEditPreConfirm =
    Boolean(activePlan) &&
    !isViewingOldPlan &&
    !isViewingHistory &&
    !connectionLocked &&
    task.can_decide &&
    !task.readonly_workspace_only &&
    decision?.decision_type === 'PLAN_CONFIRM';

  const canEnterSupplement =
    Boolean(activePlan) &&
    !isViewingOldPlan &&
    !isViewingHistory &&
    !connectionLocked &&
    task.can_decide &&
    !task.readonly_workspace_only &&
    ((Boolean(approvedPlanId) && !activeRun?.testing_started_at) ||
      availableActions.includes('STEPS_SUPPLEMENT'));

  if (!activePlan) {
    return (
      <section className="flat-section stack-12" data-testid="plan-empty-section">
        <h2 className="section-title">
          需求目标与规则基线（<span className="mono">{revision?.pinned_policy_release_id || '待冻结'}</span>）
        </h2>
        <div className="callout-strip">{revision?.goal ?? '暂无需求目标说明'}</div>
      </section>
    );
  }

  const updateTcField = (idx: number, patch: Partial<PlanTestcaseItem>) => {
    setDraftTestcases((prev) => prev.map((tc, i) => (i === idx ? { ...tc, ...patch } : tc)));
    setDirtyTestcases(true);
  };

  const handleAddTestcase = () => {
    const nextIdx = draftTestcases.length + 1;
    setDraftTestcases((prev) => [
      ...prev,
      {
        id: `TC-NEW-${nextIdx}`,
        ac_id: `A${nextIdx}`,
        title: '',
        steps: ['输入测试前置条件'],
        expected_result: '',
      },
    ]);
    setDirtyTestcases(true);
  };

  const handleSaveTestcases = async () => {
    setLocalError(null);
    if (!decision) return;
    if (draftTestcases.some((tc) => !tc.title.trim() || !tc.expected_result.trim())) {
      setLocalError('每条测试用例须填写完整标题与预期结果。');
      return;
    }
    const planTextChanged = draftPlanText.trim() && draftPlanText.trim() !== activePlan.plan;
    await onSaveTestcases(activePlan.plan_version_id, {
      expected_state_version: task.state_version,
      expected_todo_version: decision.todo_version,
      plan: planTextChanged ? draftPlanText.trim() : undefined,
      testcases: draftTestcases.map((tc) => ({
        id: tc.id,
        ac_id: tc.ac_id,
        title: tc.title.trim(),
        steps: tc.steps.map((s) => s.trim()).filter(Boolean),
        expected_result: tc.expected_result.trim(),
      })),
    });
    setDirtyTestcases(false);
  };

  const handleSubmitSupplement = async () => {
    setLocalError(null);
    const originalById = new Map(activePlan.testcases.map((tc) => [tc.id, tc]));
    const changed = draftTestcases.filter((tc) => {
      const orig = originalById.get(tc.id);
      return orig && orig.steps.join('\n') !== tc.steps.join('\n');
    });
    if (changed.length === 0) {
      setLocalError('请至少补充或调整 1 条测试用例的步骤后再提交局部重确认。');
      return;
    }
    if (!supplementReason.trim()) {
      setLocalError('请填写补充测试步骤的原因说明。');
      return;
    }
    const targetPlanId = approvedPlanId ?? activePlan.plan_version_id;
    await onSubmitStepsSupplement(targetPlanId, {
      expected_state_version: task.state_version,
      changed_testcases: changed.map((tc) => ({
        id: tc.id,
        steps: tc.steps.map((s) => s.trim()).filter(Boolean),
      })),
      reason: supplementReason.trim(),
    });
    setSupplementMode(false);
    setSupplementReason('');
    setDirtyTestcases(false);
  };

  const changedIdsInSupplement = new Set(
    draftTestcases
      .filter((tc) => {
        const orig = activePlan.testcases.find((o) => o.id === tc.id);
        return orig && orig.steps.join('\n') !== tc.steps.join('\n');
      })
      .map((tc) => tc.ac_id),
  );
  const preservedIdsInSupplement = activePlan.testcases
    .filter((tc) => !changedIdsInSupplement.has(tc.ac_id))
    .map((tc) => tc.ac_id);

  const rejectionText = activePlan.rejection_reason ?? activePlan.reason;

  return (
    <div className="stack-24" data-testid="plan-and-testcase-editor">
      <section className="flat-section stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <h2 className="section-title">
              方案设计（<span className="mono">方案 {activePlan.plan_no}</span>）
            </h2>
            {sortedPlans.length > 1 ? (
              <div className="filter-chips" role="group" aria-label="方案版本切换">
                {sortedPlans.map((plan) => (
                  <button
                    key={plan.plan_version_id}
                    type="button"
                    className={`chip-btn ${plan.plan_version_id === activePlan.plan_version_id ? 'active' : ''}`}
                    data-plan-version={plan.plan_no}
                    onClick={() => setSelectedPlanId(plan.plan_version_id)}
                  >
                    方案 {plan.plan_no}
                    {plan.plan_version_id === latestPlan?.plan_version_id ? '（当前）' : '（历史）'}
                  </button>
                ))}
              </div>
            ) : null}
          </div>

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {previousPlan ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                data-testid="toggle-plan-diff-btn"
                onClick={() => setShowDiff((v) => !v)}
              >
                {showDiff
                  ? '隐藏方案 Diff 对照'
                  : `查看方案 ${previousPlan.plan_no} → ${latestPlan!.plan_no} 差异`}
              </button>
            ) : null}
            {canEnterSupplement ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                data-testid="toggle-steps-supplement-btn"
                onClick={() => {
                  setSupplementMode((v) => !v);
                  setDraftTestcases(activePlan.testcases);
                  setDirtyTestcases(false);
                }}
              >
                {supplementMode ? '取消补步骤' : '开测前仅补步骤'}
              </button>
            ) : null}
          </div>
        </div>

        {rejectionText ? (
          <blockquote className="rejection-quote" data-testid="plan-rejection-reason">
            <strong>变更/退回说明：</strong>
            {rejectionText}
          </blockquote>
        ) : null}

        <AIPlanMetaStrip plan={activePlan} />

        <div className="callout-strip stack-8">
          {supplementMode ? (
            <span className="locked-inline-label">
              <LockIcon size={14} /> 方案正文与仓库范围已锁定只读（仅允许补充测试步骤）
            </span>
          ) : null}
          {canEditPreConfirm && !supplementMode ? (
            <textarea
              className="input"
              aria-label="方案正文说明"
              rows={2}
              value={draftPlanText}
              onChange={(e) => {
                setDraftPlanText(e.target.value);
                setDirtyTestcases(true);
              }}
            />
          ) : (
            <div>{activePlan.plan}</div>
          )}
        </div>

        {showDiff && previousPlan && latestPlan ? (
          <PlanDiffPanel previousPlan={previousPlan} latestPlan={latestPlan} />
        ) : null}

        <PlanRepoBaselineTable plan={activePlan} />
      </section>

      <section className="flat-section stack-12" data-testid="testcase-editor-section">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">
            {supplementMode
              ? '开测前仅补步骤（目标、预期与仓库范围锁定只读）'
              : '验收测试用例编辑器'}
          </h3>
          {canEditPreConfirm && !supplementMode ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              data-testid="add-testcase-btn"
              onClick={handleAddTestcase}
            >
              + 新增用例
            </button>
          ) : null}
        </div>

        {activePlan.changed_ids.length > 0 && !supplementMode ? (
          <div className="callout-strip" data-testid="plan-changed-ids-note">
            <strong>本版局部变化用例：</strong>
            <span className="mono">{activePlan.changed_ids.join('、')}</span>（未变项沿用原确认）
          </div>
        ) : null}

        {supplementMode ? (
          <div className="callout-strip" data-testid="steps-supplement-preserved-note">
            <strong>局部重确认范围：</strong>
            变化用例：
            <span className="mono">
              {changedIdsInSupplement.size > 0
                ? Array.from(changedIdsInSupplement).join('、')
                : '尚未修改步骤'}
            </span>
            {' · '}沿用原确认：
            <span className="mono">
              {preservedIdsInSupplement.join('、') || '无'} 与原方案/仓库范围
            </span>
          </div>
        ) : null}

        <div className="stack-12">
          {draftTestcases.map((tc, idx) => (
            <TestcaseCardItem
              key={tc.id}
              testcase={tc}
              canEditFull={canEditPreConfirm && !supplementMode}
              supplementMode={supplementMode}
              onUpdate={(patch) => updateTcField(idx, patch)}
            />
          ))}
        </div>

        {supplementMode ? (
          <div className="stack-8">
            <label htmlFor="supplement-reason" className="field-label">
              补充测试步骤原因（必填）
            </label>
            <input
              id="supplement-reason"
              className="input"
              data-testid="steps-supplement-reason"
              value={supplementReason}
              onChange={(e) => setSupplementReason(e.target.value)}
              placeholder="例如：补充校验清空条件后的页码与空态提示"
            />
          </div>
        ) : null}

        {localError ? <div className="field-error">{localError}</div> : null}

        {canEditPreConfirm && !supplementMode ? (
          <div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!dirtyTestcases || writeBusy || connectionLocked}
              data-testid="save-testcases-btn"
              onClick={() => void handleSaveTestcases()}
            >
              {writeBusy ? '正在保存用例...' : '保存用例修改（递增待办版本）'}
            </button>
          </div>
        ) : null}

        {supplementMode ? (
          <div>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={writeBusy || connectionLocked}
              data-testid="submit-steps-supplement-btn"
              onClick={() => void handleSubmitSupplement()}
            >
              {writeBusy ? '正在提交...' : '提交步骤补充并生成局部重确认'}
            </button>
          </div>
        ) : null}
      </section>
    </div>
  );
}
