import { useState } from 'react';
import type { AcceptanceCriterion } from '../api/types';
import type { AcceptanceRepoItem, Wave3DecisionPayload } from '../api/wave3Types';

export interface AcceptanceRejectFormProps {
  criteria: AcceptanceCriterion[];
  disabled: boolean;
  onCancel: () => void;
  onSubmitReject: (reason: string, payload: Wave3DecisionPayload) => Promise<void>;
}

export function AcceptanceRejectForm({
  criteria,
  disabled,
  onCancel,
  onSubmitReject,
}: AcceptanceRejectFormProps) {
  const [failedAcIds, setFailedAcIds] = useState<string[]>(() =>
    criteria.length > 0 ? [criteria[0]!.id] : ['A1'],
  );
  const [reproSteps, setReproSteps] = useState('');
  const [expectedBehavior, setExpectedBehavior] = useState('');
  const [actualBehavior, setActualBehavior] = useState('');
  const [extraCaseTitle, setExtraCaseTitle] = useState('');
  const [rejectErr, setRejectErr] = useState<string | null>(null);

  const handleSubmit = async () => {
    if (disabled) return;
    if (failedAcIds.length === 0) {
      setRejectErr('请至少勾选一条未通过的验收条件。');
      return;
    }
    if (!reproSteps.trim() || !expectedBehavior.trim() || !actualBehavior.trim()) {
      setRejectErr('请完整填写复现步骤、预期结果与实际结果。');
      return;
    }
    setRejectErr(null);
    const parsedSteps = reproSteps
      .trim()
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    const updatedTestcases = [
      {
        id: extraCaseTitle.trim()
          ? `TC-ACC-${Date.now().toString(36).slice(-4)}`
          : `TC-ACC-${failedAcIds[0]}`,
        ac_id: failedAcIds[0]!,
        title: extraCaseTitle.trim() || `补测 ${failedAcIds[0]} 验收退回场景`,
        steps: parsedSteps.length > 0 ? parsedSteps : [reproSteps.trim()],
        expected_result: expectedBehavior.trim(),
      },
    ];
    await onSubmitReject(`${failedAcIds.join(',')} 验收不通过，退回原版补场景修复`, {
      failed_ac_ids: failedAcIds,
      repro_steps: reproSteps.trim(),
      expected_behavior: expectedBehavior.trim(),
      actual_behavior: actualBehavior.trim(),
      updated_testcases: updatedTestcases,
    });
  };

  return (
    <div className="callout-strip stack-12" data-testid="acceptance-reject-form">
      <div style={{ fontWeight: 600, fontSize: 13 }}>
        退回原版补场景修复（留在当前需求版本，自动修复次数继续累计）
      </div>
      <div className="stack-8">
        <div className="field-label">关联未通过验收条件</div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          {(criteria.length > 0 ? criteria : [{ id: 'A1', title: '验收条件 A1' }]).map((ac) => (
            <label key={ac.id} className="switch-label">
              <input
                type="checkbox"
                checked={failedAcIds.includes(ac.id)}
                onChange={(e) =>
                  setFailedAcIds((prev) =>
                    e.target.checked
                      ? Array.from(new Set([...prev, ac.id]))
                      : prev.filter((id) => id !== ac.id),
                  )
                }
              />
              <span className="mono">{ac.id}</span>
            </label>
          ))}
        </div>
      </div>
      <div className="stack-8">
        <label htmlFor="reject-repro-steps" className="field-label">
          复现步骤（必填）
        </label>
        <textarea
          id="reject-repro-steps"
          className="input"
          rows={2}
          data-testid="reject-repro-steps-input"
          value={reproSteps}
          onChange={(e) => setReproSteps(e.target.value)}
          placeholder="例如：切至订单列表第 2 页后输入完整订单号查询"
        />
      </div>
      <div className="stack-8">
        <label htmlFor="reject-expected" className="field-label">
          预期结果（必填）
        </label>
        <input
          id="reject-expected"
          className="input"
          data-testid="reject-expected-input"
          value={expectedBehavior}
          onChange={(e) => setExpectedBehavior(e.target.value)}
          placeholder="应返回精确命中的唯一订单并重置到第 1 页"
        />
      </div>
      <div className="stack-8">
        <label htmlFor="reject-actual" className="field-label">
          实际结果（必填）
        </label>
        <input
          id="reject-actual"
          className="input"
          data-testid="reject-actual-input"
          value={actualBehavior}
          onChange={(e) => setActualBehavior(e.target.value)}
          placeholder="第 2 页查询返回空列表"
        />
      </div>
      <div className="stack-8">
        <label htmlFor="reject-extra-tc" className="field-label">
          补充测试用例标题（选填，确认退回即同步确认变化用例）
        </label>
        <input
          id="reject-extra-tc"
          className="input"
          data-testid="reject-extra-tc-input"
          value={extraCaseTitle}
          onChange={(e) => setExtraCaseTitle(e.target.value)}
          placeholder="例如：第 2 页输入精确订单号应自动回第 1 页命中"
        />
      </div>
      {rejectErr ? <div className="field-error">{rejectErr}</div> : null}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          className="btn btn-danger-outline btn-sm"
          data-testid="confirm-acceptance-reject-btn"
          disabled={disabled}
          onClick={() => void handleSubmit()}
        >
          确认退回原版修复
        </button>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onCancel}>
          收起
        </button>
      </div>
    </div>
  );
}

export interface AcceptanceAbandonModalProps {
  mrRepos: AcceptanceRepoItem[];
  disabled: boolean;
  onClose: () => void;
  onSubmitAbandon: (reason: string, payload: Wave3DecisionPayload) => Promise<void>;
}

export function AcceptanceAbandonModal({
  mrRepos,
  disabled,
  onClose,
  onSubmitAbandon,
}: AcceptanceAbandonModalProps) {
  const [abandonReason, setAbandonReason] = useState('');
  const [abandonPlan, setAbandonPlan] = useState('');
  const [ackedMrs, setAckedMrs] = useState<Record<string, boolean>>({});
  const [abandonErr, setAbandonErr] = useState<string | null>(null);

  const handleSubmit = async () => {
    if (disabled) return;
    const allAcked = mrRepos.every((r) => Boolean(ackedMrs[`${r.repo_key}:${r.mr_ref}`]));
    if (!abandonReason.trim() || !abandonPlan.trim() || !allAcked) {
      setAbandonErr('请填写放弃原因、遗留 MR 处理计划，并逐条勾选确认全部已交付 MR。');
      return;
    }
    setAbandonErr(null);
    await onSubmitAbandon(abandonReason.trim(), {
      acknowledged_legacy_mrs: mrRepos.map((r) => ({
        repo_key: r.repo_key,
        mr_ref: r.mr_ref ?? 'UNREF',
      })),
      followup_plan: abandonPlan.trim(),
    });
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="abandon-acc-title"
      data-testid="abandon-acceptance-modal"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card stack-12">
        <h2 id="abandon-acc-title" className="section-title">
          确认放弃本轮验收（不计入成功交付）
        </h2>
        <div
          className="callout-strip"
          role="alert"
          style={{ background: 'var(--warn-soft)', color: 'var(--warn)' }}
        >
          平台不会自动关闭外部已建 MR，也不会自动删除远端分支；放弃后任务将记为「验收已放弃（不计成功）」。
        </div>
        <div className="stack-8">
          <label htmlFor="abandon-reason-input" className="field-label">
            放弃原因（必填）
          </label>
          <textarea
            id="abandon-reason-input"
            className="input"
            rows={2}
            data-testid="abandon-reason-input"
            value={abandonReason}
            onChange={(e) => setAbandonReason(e.target.value)}
          />
        </div>
        {mrRepos.length > 0 ? (
          <div className="stack-8">
            <div className="field-label">逐条确认已知晓的遗留 MR（必选）</div>
            {mrRepos.map((r) => {
              const key = `${r.repo_key}:${r.mr_ref}`;
              return (
                <label key={key} className="switch-label">
                  <input
                    type="checkbox"
                    data-testid={`abandon-ack-${r.repo_key}`}
                    checked={Boolean(ackedMrs[key])}
                    onChange={(e) =>
                      setAckedMrs((prev) => ({ ...prev, [key]: e.target.checked }))
                    }
                  />
                  <span className="mono">
                    {r.repo_key} {r.mr_ref}
                  </span>
                </label>
              );
            })}
          </div>
        ) : null}
        <div className="stack-8">
          <label htmlFor="abandon-plan-input" className="field-label">
            遗留 MR 后续人工处理计划（必填）
          </label>
          <textarea
            id="abandon-plan-input"
            className="input"
            rows={2}
            data-testid="abandon-plan-input"
            value={abandonPlan}
            onChange={(e) => setAbandonPlan(e.target.value)}
          />
        </div>
        {abandonErr ? <div className="field-error">{abandonErr}</div> : null}
        <div className="modal-actions">
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-danger-outline btn-sm"
            data-testid="confirm-abandon-acceptance-btn"
            disabled={disabled}
            onClick={() => void handleSubmit()}
          >
            确认放弃本轮验收
          </button>
        </div>
      </div>
    </div>
  );
}
