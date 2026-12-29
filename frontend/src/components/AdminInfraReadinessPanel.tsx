import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import type { DrainExecutionNodeRequest } from '../api/executionNodeTypes';
import type { InfraProbeStatus, InfraReadinessSnapshot } from '../api/infraReadiness';
import type { HealthResponse } from '../api/types';
import { ViewSkeleton } from './ViewSkeleton';

const LazyAdminExecutionNodesTable = lazy(() =>
  import('./AdminExecutionNodesTable').then((m) => ({
    default: m.AdminExecutionNodesTable,
  })),
);

export interface AdminInfraReadinessPanelProps {
  canViewInfraReadiness: boolean;
  canDrainNodes?: boolean;
  connectionLocked?: boolean;
  writeBusy?: boolean;
  apiClient: ReadOnlyApiClient;
  health?: HealthResponse | null;
  onDrainNode?: (nodeId: string, body: DrainExecutionNodeRequest) => Promise<void>;
}

type PanelState =
  | { kind: 'loading' }
  | { kind: 'ready'; snapshot: InfraReadinessSnapshot }
  | { kind: 'not_enabled' }
  | { kind: 'unavailable'; detail: string };

function statusBadgeMeta(status: InfraProbeStatus): {
  label: string;
  className: string;
  barClass: string;
} {
  switch (status) {
    case 'READY':
      return { label: '✓ 就绪 (READY)', className: 'badge-ok', barClass: 'bar-ok' };
    case 'DEGRADED':
      return { label: '! 降级 (DEGRADED)', className: 'badge-warn', barClass: 'bar-warn' };
    case 'UNREACHABLE':
      return { label: '✕ 不可达 (UNREACHABLE)', className: 'badge-danger', barClass: 'bar-danger' };
    case 'NOT_CONFIGURED':
    default:
      return { label: '○ 未配置 (NOT_CONFIGURED)', className: 'badge-neutral', barClass: '' };
  }
}

/**
 * 管理中心「试点基础设施就绪度」7+1 只读脱敏探针矩阵 + 懒加载独立执行节点运维子表：
 * - 严格治理能力门禁，普通研发完全不可见，绝不展示任何他人任务代办按钮；
 * - 兼容旧 6 项后端响应：缺失的第 7、8 项降级渲染为 NOT_CONFIGURED 且不拉低既有组件；
 * - 旧后端返回 404/501 时静默降级为中性占位，零红错横幅与控制台报错；
 * - 仅渲染白名单脱敏字段，绝不透出任何凭据/Token/Secret/DSN/Cookie。
 */
export function AdminInfraReadinessPanel({
  canViewInfraReadiness,
  canDrainNodes = false,
  connectionLocked = false,
  writeBusy = false,
  apiClient,
  health,
  onDrainNode,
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
    <div className="stack-24" data-testid="admin-infra-readiness-wrapper">
      <section className="flat-section stack-16" data-testid="admin-infra-readiness-panel">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div>
            <h2 className="section-title">全栈基础设施就绪度（7+1 只读脱敏探针矩阵）</h2>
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
            正在执行 7+1 只读基础设施探针检测（gitlab / docker / minio / temporal / oidc / ai_executor / execution_node / browser_runner）...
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
              当前控制面未开放 <span className="mono">/v2/admin/infra-readiness</span> 探针端点（或处于本地轻量模式），不影响既有研发与交付功能；待后端启用后点击「重新探测」即可查看 7+1 全栈探针矩阵。
            </p>
          </div>
        ) : null}

        {state.kind === 'unavailable' ? (
          <div className="focus-panel bar-warn stack-8" data-testid="infra-readiness-unavailable">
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
            <div
              className={`focus-panel ${statusBadgeMeta(state.snapshot.overall_status).barClass} stack-12`}
              data-testid="infra-readiness-summary"
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <span
                  className={`badge ${statusBadgeMeta(state.snapshot.overall_status).className}`}
                  data-testid="infra-overall-status-badge"
                >
                  总态：{statusBadgeMeta(state.snapshot.overall_status).label}
                </span>
                <span className="code-chip mono tabular" data-testid="infra-ready-count-chip">
                  {state.snapshot.ready_count}/{state.snapshot.total_count} {state.snapshot.overall_status}
                </span>
                <span className="code-chip">mode: {state.snapshot.mode}</span>
                <span className="code-chip">checked_at: {state.snapshot.checked_at ?? '—'}</span>
                {!state.snapshot.has_extended_probes ? (
                  <span className="badge badge-neutral" data-testid="infra-legacy-compat-badge">
                    旧 6 项后端兼容模式
                  </span>
                ) : null}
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
                  {state.snapshot.all_components.map((item) => {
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

      {state.kind === 'ready'
        ? (() => {
            const nodeProbe = state.snapshot.all_components.find((c) => c.key === 'execution_node');
            const nodeRegistryEnabled = Boolean(nodeProbe && nodeProbe.status !== 'NOT_CONFIGURED');
            const rawMode = nodeProbe?.mode?.trim();
            const nodeMode =
              rawMode && rawMode !== '未上报' && rawMode !== '未配置' && rawMode !== '未声明'
                ? rawMode
                : 'LOCAL_TICK';

            if (!nodeRegistryEnabled) {
              return (
                <section className="flat-section stack-8" data-testid="execution-nodes-not-enabled">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span className="badge badge-neutral">○ 未启用独立执行节点注册表</span>
                    <span className="code-chip mono">{nodeMode}</span>
                  </div>
                  <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
                    当前运行模式为 <span className="mono">{nodeMode}</span>，尚未启用独立执行节点注册表，不自动探测{' '}
                    <span className="mono">/v2/admin/execution-nodes</span>。
                  </p>
                </section>
              );
            }

            return (
              <Suspense fallback={<ViewSkeleton variant="panel" label="正在按需加载独立执行节点运维表..." />}>
                <LazyAdminExecutionNodesTable
                  canViewNodes={canViewInfraReadiness}
                  canDrainNodes={canDrainNodes}
                  connectionLocked={connectionLocked}
                  writeBusy={writeBusy}
                  apiClient={apiClient}
                  onDrainNode={onDrainNode}
                />
              </Suspense>
            );
          })()
        : null}
    </div>
  );
}

export default AdminInfraReadinessPanel;
