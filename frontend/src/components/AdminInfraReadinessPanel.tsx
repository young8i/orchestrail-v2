import { useCallback, useEffect, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import type { InfraProbeStatus, InfraReadinessSnapshot } from '../api/infraReadiness';
import type { HealthResponse } from '../api/types';

export interface AdminInfraReadinessPanelProps {
  canViewInfraReadiness: boolean;
  apiClient: ReadOnlyApiClient;
  health?: HealthResponse | null;
}

type PanelState =
  | { kind: 'loading' }
  | { kind: 'ready'; snapshot: InfraReadinessSnapshot }
  | { kind: 'not_enabled' }
  | { kind: 'unavailable'; detail: string };

function statusBadgeMeta(status: InfraProbeStatus): { label: string; className: string } {
  switch (status) {
    case 'READY':
      return { label: '✓ 就绪 (READY)', className: 'badge-ok' };
    case 'DEGRADED':
      return { label: '降级 (DEGRADED)', className: 'badge-warn' };
    case 'UNREACHABLE':
      return { label: '不可达 (UNREACHABLE)', className: 'badge-danger' };
    case 'NOT_CONFIGURED':
    default:
      return { label: '未配置 (NOT_CONFIGURED)', className: 'badge-neutral' };
  }
}

/**
 * 管理中心「试点基础设施就绪度」只读面板：
 * - 严格受治理能力门禁控制（can_view_audit_logs || can_verify_ops_safe_stop || can_trigger_emergency_halt）；
 * - 普通研发角色完全不可见，且绝不展示任何他人任务代办按钮；
 * - 旧后端返回 404/501 时静默降级为中性占位，绝不弹出红错横幅或产生控制台报错；
 * - 仅渲染白名单脱敏字段（status / mode / checked_at / summary），绝不透出任何凭据/Token/Secret/DSN。
 */
export function AdminInfraReadinessPanel({
  canViewInfraReadiness,
  apiClient,
  health,
}: AdminInfraReadinessPanelProps) {
  const [state, setState] = useState<PanelState>(() =>
    health?.infra_readiness_enabled === false ? { kind: 'not_enabled' } : { kind: 'loading' },
  );
  const [refreshing, setRefreshing] = useState(false);

  const probeReadiness = useCallback(
    async (signal?: AbortSignal) => {
      setRefreshing(true);
      try {
        const res = await apiClient.getAdminInfraReadiness(signal);
        if (signal?.aborted) return;
        if (!res.available) {
          setState({ kind: 'not_enabled' });
          return;
        }
        setState({ kind: 'ready', snapshot: res.data });
      } catch (err) {
        if (signal?.aborted) return;
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setState({
          kind: 'unavailable',
          detail: '当前暂时无法获取基础设施就绪度探针结果，请稍后点击「重新探测」重试。',
        });
      } finally {
        if (!signal?.aborted) {
          setRefreshing(false);
        }
      }
    },
    [apiClient],
  );

  useEffect(() => {
    if (!canViewInfraReadiness) return;
    if (health?.infra_readiness_enabled === false) {
      setState({ kind: 'not_enabled' });
      return;
    }
    const ctrl = new AbortController();
    void probeReadiness(ctrl.signal);
    return () => ctrl.abort();
  }, [canViewInfraReadiness, health?.infra_readiness_enabled, probeReadiness]);

  if (!canViewInfraReadiness) {
    return null;
  }

  return (
    <section className="flat-section stack-16" data-testid="admin-infra-readiness-panel">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div>
          <h2 className="section-title">试点基础设施就绪度（只读脱敏探针）</h2>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>
            <span className="mono">GET /v2/admin/infra-readiness</span> · 仅展示脱敏状态与运行模式，严禁暴露凭据/Token/Secret/DSN
          </div>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={refreshing}
          data-testid="infra-readiness-refresh-btn"
          onClick={() => void probeReadiness()}
        >
          {refreshing ? '探测中...' : '重新探测'}
        </button>
      </div>

      {state.kind === 'loading' ? (
        <div className="empty-state" data-testid="infra-readiness-loading">
          正在执行只读基础设施探针检测（gitlab / docker / minio / temporal / oidc / ai_executor）...
        </div>
      ) : null}

      {state.kind === 'not_enabled' ? (
        <div className="focus-panel stack-8" data-testid="infra-readiness-not-enabled">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className="badge badge-neutral">未启用</span>
            <strong style={{ fontSize: 14, color: 'var(--text-primary)' }}>
              当前环境未启用基础设施就绪度探针
            </strong>
          </div>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
            当前控制面未开放 <span className="mono">/v2/admin/infra-readiness</span> 探针端点（或处于本地轻量模式），不影响既有研发与交付功能；待后端启用基础设施探针后，可点击右上角「重新探测」即时查看 6 项组件（含 AI 执行器）状态。
          </p>
        </div>
      ) : null}

      {state.kind === 'unavailable' ? (
        <div className="focus-panel stack-8" data-testid="infra-readiness-unavailable">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className="badge badge-warn">探测暂不可用</span>
            <strong style={{ fontSize: 14, color: 'var(--text-primary)' }}>
              未能读取基础设施就绪度探针
            </strong>
          </div>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>{state.detail}</p>
        </div>
      ) : null}

      {state.kind === 'ready' ? (
        <>
          <div className="focus-panel stack-12" data-testid="infra-readiness-summary">
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <span
                className={`badge ${statusBadgeMeta(state.snapshot.overall_status).className}`}
                data-testid="infra-overall-status-badge"
              >
                总态：{statusBadgeMeta(state.snapshot.overall_status).label}
              </span>
              <span className="code-chip">mode: {state.snapshot.mode}</span>
              <span className="code-chip">
                checked_at: {state.snapshot.checked_at ?? '—'}
              </span>
            </div>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              {state.snapshot.summary}
            </p>
          </div>

          <div className="table-wrap">
            <table className="responsive-table" data-testid="infra-readiness-table">
              <thead>
                <tr>
                  <th>组件</th>
                  <th>探针状态</th>
                  <th>运行模式（mode）</th>
                  <th>最近探测时间</th>
                  <th>脱敏摘要</th>
                </tr>
              </thead>
              <tbody>
                {state.snapshot.components.map((item) => {
                  const badge = statusBadgeMeta(item.status);
                  return (
                    <tr key={item.key} data-testid={`infra-probe-row-${item.key}`}>
                      <td className="cell-primary">
                        <div style={{ fontWeight: 600 }}>{item.label}</div>
                        <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                          {item.key}
                        </div>
                      </td>
                      <td data-label="探针状态">
                        <span
                          className={`badge ${badge.className}`}
                          data-testid={`infra-probe-status-${item.key}`}
                          data-status={item.status}
                        >
                          {badge.label}
                        </span>
                      </td>
                      <td data-label="运行模式" className="mono">{item.mode}</td>
                      <td data-label="最近探测" className="mono">{item.checked_at ?? '—'}</td>
                      <td data-label="脱敏摘要">{item.summary}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </section>
  );
}

export default AdminInfraReadinessPanel;
