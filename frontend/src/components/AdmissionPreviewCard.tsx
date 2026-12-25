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
}

export function AdmissionPreviewCard({
  projectReadiness,
  title,
  goal,
  criteria,
  deliveryMode,
  serverMissingItems,
  hasDuplicateUnconfirmed,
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
      <section className="focus-panel bar-accent stack-12">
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
                模拟交付模式（V2-2 默认 · 真实远端写入为 0，无真实 MR）
              </span>
            ) : (
              <span>正式交付模式（真实写入能力将于 V2-3 启用）</span>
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
      </section>
    </aside>
  );
}
