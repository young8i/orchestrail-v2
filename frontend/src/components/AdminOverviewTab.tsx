import type { AuthSession, HealthResponse, SseConnectionState } from '../api/types';
import type { SseStatusMeta } from '../sse/taskEventStream';

export interface AdminOverviewTabProps {
  authSession: AuthSession;
  health: HealthResponse | null;
  sseState: SseConnectionState;
  sseMeta: SseStatusMeta;
  activeTaskId: string | null;
}

export function AdminOverviewTab({
  authSession,
  health,
  sseState,
  sseMeta,
  activeTaskId,
}: AdminOverviewTabProps) {
  const { capabilities, milestone } = authSession;
  const canManageEmergencyHalt = Boolean(
    capabilities.can_trigger_emergency_halt || capabilities.can_manage_emergency_halt,
  );
  const canManageOnboarding = Boolean(capabilities.can_manage_project_onboarding);

  const capRows: Array<{
    key: keyof typeof capabilities;
    label: string;
    granted: boolean;
    scopeNote: string;
  }> = [
    {
      key: 'can_create_task',
      label: '创建本人研发任务',
      granted: capabilities.can_create_task,
      scopeNote: '负责人自动绑定为当前本人，不可代建转派',
    },
    {
      key: 'can_manage_project_policy',
      label: '配置项目可选自动检查',
      granted: capabilities.can_manage_project_policy,
      scopeNote: '仅可调整可选检查，不可关闭平台 4 项必做门禁',
    },
    {
      key: 'can_manage_project_onboarding',
      label: '业务项目与仓库可视化接入治理',
      granted: canManageOnboarding,
      scopeNote: '仅限 PLATFORM_ADMIN 录入/轮换/核验/启停业务项目，默认锁定 SIMULATION 零远端写入',
    },
    {
      key: 'can_trigger_emergency_halt',
      label: '触发/解除紧急停用与软预算放行',
      granted: canManageEmergencyHalt,
      scopeNote: '须二次确认，不改写任务已冻结检查规则，不授予任务代办权',
    },
    {
      key: 'can_verify_ops_safe_stop',
      label: '核实失联节点安全结束',
      granted: capabilities.can_verify_ops_safe_stop,
      scopeNote: '须附独立停机证据，不授予任务业务代办权',
    },
    {
      key: 'can_review_quarantine',
      label: '独立安全隔离原件复查',
      granted: capabilities.can_review_quarantine,
      scopeNote: '严禁任务本人与本轮开发者查看原件（V2-034）',
    },
    {
      key: 'can_view_audit_logs',
      label: '检索脱敏审计台账',
      granted: capabilities.can_view_audit_logs,
      scopeNote: '只读审计检索，不含隔离原件与导出能力',
    },
  ];

  return (
    <>
      <section className="flat-section stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">控制面与交付内核态（只读）</h2>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            服务与交付内核运行态
          </span>
        </div>
        <div className="focus-panel stack-12">
          <div className="kv-list">
            <div className="kv-k">服务状态</div>
            <div className="kv-v mono">{health?.status ?? '未读取'}</div>
            <div className="kv-k">当前里程碑</div>
            <div className="kv-v mono">{health?.milestone ?? milestone}</div>
            <div className="kv-k">运行模式</div>
            <div className="kv-v mono">{health?.mode ?? '—'}</div>
            <div className="kv-k">Git 交付内核</div>
            <div className="kv-v mono">{health?.git_delivery_integration ?? '—'}</div>
            <div className="kv-k">调度与浏览器默认驱动</div>
            <div className="kv-v mono">
              {health?.dispatch_mode ?? 'LOCAL_TICK'} ·{' '}
              {health?.default_browser_runner ?? 'playwright_chromium'} · 默认交付{' '}
              {health?.default_delivery_mode ?? 'SIMULATION'}
            </div>
            <div className="kv-k">外部 MCP 依赖</div>
            <div className="kv-v mono">
              {health ? (health.external_mcp_required ? 'true' : 'false（内置受控执行）') : '—'}
            </div>
            <div className="kv-k">鉴权适配模式</div>
            <div className="kv-v mono">{authSession.mode}</div>
            <div className="kv-k">SSE 实时通道</div>
            <div className="kv-v mono">
              {sseState}
              {activeTaskId ? ` · ${activeTaskId}` : ''} · Last-Event-ID:{' '}
              {sseMeta.lastEventId ?? '—'}
            </div>
          </div>
        </div>
      </section>

      <section className="flat-section stack-12" data-testid="capabilities-table">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">当前会话角色与 7 项能力声明</h2>
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            {authSession.actor ? `${authSession.actor.name} (${authSession.actor.id})` : '未登录'}
          </span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>能力标识</th>
                <th>能力名称</th>
                <th>授予态</th>
                <th>边界说明</th>
              </tr>
            </thead>
            <tbody>
              {capRows.map((row) => (
                <tr key={row.key}>
                  <td className="mono">{row.key}</td>
                  <td>
                    <strong>{row.label}</strong>
                  </td>
                  <td>
                    <span className={row.granted ? 'st-ok' : 'st-muted'}>
                      {row.granted ? '✓ 已授予' : '未授予'}
                    </span>
                  </td>
                  <td>{row.scopeNote}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
