import type { TaskRetentionResponse } from '../api/wave3Types';
import { LockIcon } from './Icons';

export interface RetentionNoticeCardProps {
  retention: TaskRetentionResponse;
}

/**
 * 90 天本人普通访问 / 365 天脱敏审计证据留存展示与到期占位卡（F-45、S86、V2-090）：
 * - 满 90 天到期后严禁渲染普通截图、报告正文或任何下载链接；
 * - 明确展示 90d/365d 分级留存日期与未决审计保留（audit_hold）状态。
 */
export function RetentionNoticeCard({ retention }: RetentionNoticeCardProps) {
  const isExpired = retention.user_access_expired;

  return (
    <section
      className={`retention-card ${isExpired ? 'expired' : ''} stack-12`}
      data-testid={isExpired ? 'retention-expired-placeholder' : 'retention-policy-card'}
      aria-label="证据留存生命周期"
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <LockIcon size={16} />
          <h3 className="subsection-title">
            {isExpired
              ? '普通访问期（结案后 90 天）已到期 · 已停止普通展示'
              : '证据分级留存周期（本人 90 天 / 脱敏审计 365 天）'}
          </h3>
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <span className={`badge ${isExpired ? 'badge-warn' : 'badge-ok'}`}>
            {isExpired ? '普通访问已关闭（90d 到期）' : '本人 90 天访问有效'}
          </span>
          <span className="code-chip">{retention.policy_source}</span>
          {retention.audit_hold ? (
            <span className="badge badge-accent">未决审计保全中（audit_hold）</span>
          ) : null}
        </div>
      </div>

      {isExpired ? (
        <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
          普通访问期（结案后 90 天）已到期，受权限与留存策略约束已关闭普通查看并卸载普通截图视图；脱敏审计材料按策略保留至结案后 365 天，如有未决审计将继续保留（授权审计人员可在管理中心只读检索）。
        </div>
      ) : (
        <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
          任务结案后 90 天内仍具权限的本人可查看脱敏测试报告与关键截图；脱敏审计记录保留 365 天。
        </div>
      )}

      <div className="kv-list">
        <div className="kv-k">结案状态 / 时间</div>
        <div className="kv-v mono">
          {retention.closure_state ?? '—'} · {retention.closed_at ?? '未结案'}
        </div>
        <div className="kv-k">本人普通访问截止（90d）</div>
        <div className="kv-v mono" data-testid="retention-user-access-until">
          {retention.user_access_until ?? '结案后起算 90 天'}
        </div>
        <div className="kv-k">脱敏审计留存截止（365d）</div>
        <div className="kv-v mono" data-testid="retention-audit-retain-until">
          {retention.audit_retain_until ?? '结案后起算 365 天'}
        </div>
      </div>
    </section>
  );
}
