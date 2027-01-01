import type { AdminProjectSummary } from '../../api/projectOnboardingTypes';
import {
  formatOnboardingStatus,
  formatVerifyStatus,
  isProtectedProject,
} from './onboardingHelpers';
import { projectVerification } from './onboardingVerification';

export type ProjectRowAction =
  | 'view'
  | 'edit'
  | 'rotate'
  | 'verify'
  | 'enable'
  | 'disable'
  | 'withdraw';

export interface AdminProjectListTableProps {
  items: AdminProjectSummary[];
  selectedId: string | null;
  now: number;
  effectiveCanManage: boolean;
  connectionLocked: boolean;
  verifying: boolean;
  enabling: boolean;
  onAction: (item: AdminProjectSummary, action: ProjectRowAction) => void;
}

export function AdminProjectListTable({
  items,
  selectedId,
  now,
  effectiveCanManage,
  connectionLocked,
  verifying,
  enabling,
  onAction,
}: AdminProjectListTableProps) {
  return (
    <div className="table-wrap" data-testid="onboarding-projects-table">
      <table className="responsive-table">
        <thead>
          <tr>
            <th>项目与标识</th>
            <th>仓库与传输安全</th>
            <th>凭据托管态</th>
            <th>最近 Step-1 核验</th>
            <th>运行状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const isProtected = isProtectedProject(item);
            const { status, writable, canEnable } = projectVerification(item, effectiveCanManage, now);
            const statusBadge = item.onboarding_status === 'VERIFIED' && status !== 'PASS'
              ? { label: '待重新核验', badgeClass: 'badge-warn' }
              : formatOnboardingStatus(item.onboarding_status);
            const verifyBadge = formatVerifyStatus(status, item.repo_count * 6);
            const isSelected = selectedId === item.project_id;
            return (
              <tr
                key={item.project_id}
                className={isSelected ? 'onb-row-selected' : ''}
                data-testid={`onboarding-row-${item.project_id}`}
              >
                <td className="cell-primary" data-label="项目与标识">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <strong>{item.name}</strong>
                    <span className="badge badge-neutral">
                      {isProtected
                        ? '内置演示 · 只读不可删'
                        : item.source_kind === 'WEB_MANAGED'
                          ? 'Web 托管'
                          : 'CLI 托管'}
                    </span>
                  </div>
                  <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                    {item.project_id} · v{item.config_version}
                  </span>
                </td>

                <td data-label="仓库与传输">
                  <div className="stack-6">
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      <span className="code-chip mono">
                        {item.repo_topology === 'SINGLE_REPO' ? '单仓' : '多仓'} · {item.repo_count} 仓
                      </span>
                      <span
                        className={`badge ${
                          item.transport_policy === 'CONTROLLED_INTRANET_HTTP'
                            ? 'badge-warn'
                            : 'badge-neutral'
                        }`}
                      >
                        {item.transport_policy === 'CONTROLLED_INTRANET_HTTP'
                          ? '! 受控内网 HTTP'
                          : 'HTTPS'}
                      </span>
                    </div>
                    {item.remote_origin_redacted ? (
                      <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                        {item.remote_origin_redacted}
                      </span>
                    ) : null}
                  </div>
                </td>

                <td data-label="凭据托管态">
                  <div className="stack-6">
                    <span className={item.bots_configured ? 'st-ok' : 'st-muted'}>
                      {item.bots_configured ? '✓ 双令牌已托管' : '○ 待配置'}
                    </span>
                    <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      零 DB 明文 · 永不回显
                    </span>
                  </div>
                </td>

                <td data-label="Step-1 核验">
                  <div className="stack-6">
                    <span className={verifyBadge.className}>{verifyBadge.label}</span>
                    <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      {item.last_verify_at ? item.last_verify_at.slice(0, 19).replace('T', ' ') : '—'}
                    </span>
                  </div>
                </td>

                <td data-label="运行状态">
                  <span className={`badge ${statusBadge.badgeClass}`}>{statusBadge.label}</span>
                </td>

                <td className="cell-action" data-label="操作">
                  <div className="onb-row-actions">
                    {!writable ? (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        data-testid={`view-project-btn-${item.project_id}`}
                        onClick={() => onAction(item, 'view')}
                      >
                        查看只读摘要
                      </button>
                    ) : (
                      <>
                        {canEnable ? (
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            data-testid={`quick-enable-btn-${item.project_id}`}
                            disabled={connectionLocked || enabling || verifying}
                            onClick={() => onAction(item, 'enable')}
                          >
                            启用 SIMULATION
                          </button>
                        ) : status !== 'PASS' ? (
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            data-testid={`quick-verify-btn-${item.project_id}`}
                            disabled={connectionLocked || verifying || enabling}
                            onClick={() => onAction(item, 'verify')}
                          >
                            执行只读测试
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            data-testid={`view-project-btn-${item.project_id}`}
                            onClick={() => onAction(item, 'view')}
                          >
                            查看与诊断
                          </button>
                        )}
                        {item.onboarding_status !== 'REVOKED' ? (
                          <>
                            <button
                              type="button"
                              className="btn btn-subtle btn-sm"
                              data-testid={`edit-project-btn-${item.project_id}`}
                              disabled={connectionLocked}
                              onClick={() => onAction(item, 'edit')}
                            >
                              编辑
                            </button>
                            <button
                              type="button"
                              className="btn btn-subtle btn-sm"
                              data-testid={`rotate-project-btn-${item.project_id}`}
                              disabled={connectionLocked}
                              onClick={() => onAction(item, 'rotate')}
                            >
                              轮换令牌
                            </button>
                            {item.onboarding_status === 'ACTIVE_SIMULATION' ? (
                              <button
                                type="button"
                                className="btn btn-subtle btn-sm"
                                data-testid={`disable-project-btn-${item.project_id}`}
                                disabled={connectionLocked}
                                onClick={() => onAction(item, 'disable')}
                              >
                                停用
                              </button>
                            ) : null}
                            <button
                              type="button"
                              className="btn btn-danger-outline btn-sm"
                              data-testid={`withdraw-project-btn-${item.project_id}`}
                              disabled={connectionLocked}
                              onClick={() => onAction(item, 'withdraw')}
                            >
                              撤出
                            </button>
                          </>
                        ) : null}
                      </>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
