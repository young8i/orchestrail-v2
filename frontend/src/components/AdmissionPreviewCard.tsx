import type { ProjectReadinessResponse } from '../api/types';
import type { AcceptanceCriterionDraft } from '../api/writeTypes';
import { LockIcon } from './Icons';

export interface AdmissionPreviewCardProps {
  projectReadiness: ProjectReadinessResponse | null;
  title: string;
  goal: string;
  criteria: AcceptanceCriterionDraft[];
  deliveryMode: 'SIMULATION' | 'REAL';
  serverMissingItems: string[];
  hasDuplicateUnconfirmed: boolean;
  formId?: string;
  writeDisabled?: boolean;
  writeBusy?: boolean;
  canResumeAdmission?: boolean;
  onSaveDraft?: () => void;
  onResumeAdmission?: () => void;
}

export function AdmissionPreviewCard({
  projectReadiness,
  title,
  goal,
  criteria,
  deliveryMode,
  serverMissingItems,
  hasDuplicateUnconfirmed,
  formId,
  writeDisabled = false,
  writeBusy = false,
  canResumeAdmission = false,
  onSaveDraft,
  onResumeAdmission,
}: AdmissionPreviewCardProps) {
  const validCriteriaCount = criteria.filter((c) => c.title.trim() && c.expected.trim()).length;
  const mandatoryChecks = (projectReadiness?.checks ?? []).filter((c) => c.kind === 'MANDATORY');
  const optionalChecks = (projectReadiness?.checks ?? []).filter((c) => c.kind !== 'MANDATORY');

  const clientChecks = [
    { label: '任务标题已填写', ok: title.trim().length > 0 },
    { label: '目标边界已说明', ok: goal.trim().length > 0 },
    { label: '至少 1 条可验证验收条件', ok: validCriteriaCount >= 1 },
    { label: '项目环境就绪', ok: (projectReadiness?.readiness_status ?? 'READY') === 'READY' },
    { label: '无未确认的同源拆单提醒', ok: !hasDuplicateUnconfirmed },
  ];

  return (
    <aside className="decision-col" aria-label="准入预检与规则预览" data-testid="admission-preview-card">
      <section className={`focus-panel ${deliveryMode === 'SIMULATION' ? 'bar-sim-accent' : 'bar-accent'} stack-12`}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
          <h2 className="section-title">准入预检与规则预览</h2>
          <span className="code-chip">{projectReadiness?.policy_version ?? 'policy-v2.4'}</span>
        </div>

        <ul className="check-list">
          {clientChecks.map((item) => (
            <li key={item.label} className="check-row">
              <span>{item.label}</span>
              <span className={item.ok ? 'st-ok' : 'st-warn'}>
                {item.ok ? '✓ 已就绪' : '待补齐'}
              </span>
            </li>
          ))}
        </ul>

        {serverMissingItems.length > 0 ? (
          <div className="stack-8" data-testid="preview-server-missing">
            <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--danger)' }}>
              服务端返回准入缺项（422）
            </div>
            <ul className="structured-missing-list">
              {serverMissingItems.map((m, idx) => (
                <li key={`${m}-${idx}`} className="missing-item-row">
                  <span className="st-danger">✕</span>
                  <span>{m}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <div className="stack-8">
          <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-primary)' }}>
            交付模式预览
          </div>
          <div className="callout-strip">
            {deliveryMode === 'SIMULATION' ? (
              <span className="st-sim">
                模拟交付模式 · 真实远端写入为 0，不创建真实 MR
              </span>
            ) : (
              <span className="st-accent">正式受控交付 · 仅向获准仓库创建或更新 MR</span>
            )}
          </div>
        </div>

        <div className="stack-8">
          <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-primary)' }}>
            首次进入规划将冻结的检查规则
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            <LockIcon size={12} /> 平台必做门禁（{mandatoryChecks.length || 4} 项强制开启，不可关闭）
          </div>
          {optionalChecks.length > 0 ? (
            <ul className="check-list" style={{ borderBottom: 'none', paddingBottom: 0 }}>
              {optionalChecks.map((chk) => (
                <li key={chk.name} className="check-row">
                  <span>{chk.name}</span>
                  <span className={chk.enabled ? 'st-ok' : 'st-muted'}>
                    {chk.enabled ? '启用' : '关闭'}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>

        {formId ? (
          <div className="composer-preview-actions">
            <button
              type="submit"
              form={formId}
              className={`btn ${deliveryMode === 'SIMULATION' ? 'btn-sim' : 'btn-primary'}`}
              style={{ width: '100%' }}
              disabled={writeDisabled}
              data-testid="submit-initial-revision-btn"
            >
              {writeBusy ? '正在提交准入...' : '提交并进入只读规划'}
            </button>
            {onSaveDraft ? (
              <button
                type="button"
                className="btn btn-secondary"
                style={{ width: '100%' }}
                disabled={writeDisabled}
                data-testid="save-draft-btn"
                onClick={onSaveDraft}
              >
                {writeBusy ? '保存中...' : '保存草稿'}
              </button>
            ) : null}
            {canResumeAdmission && onResumeAdmission ? (
              <button
                type="button"
                className="btn btn-primary"
                style={{ width: '100%' }}
                disabled={writeDisabled}
                data-testid="composer-resume-admission-btn"
                onClick={onResumeAdmission}
              >
                确认条件已就绪，进入规划
              </button>
            ) : null}
          </div>
        ) : null}
      </section>
    </aside>
  );
}
