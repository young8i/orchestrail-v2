import { useState } from 'react';
import { GuardBanner } from '../components/GuardBanner';
import { useWorkspace } from '../state/workspaceStore';

type AdminTab = 'overview' | 'emergency' | 'ops' | 'audit';

export function AdminCenterView() {
  const { authSession, health, sseState, sseMeta, activeTaskId, refreshAll } = useWorkspace();
  const [tab, setTab] = useState<AdminTab>('overview');

  const { capabilities, roles, milestone } = authSession;
  const hasAnyGovernanceCap =
    capabilities.can_trigger_emergency_halt ||
    capabilities.can_verify_ops_safe_stop ||
    capabilities.can_review_quarantine ||
    capabilities.can_view_audit_logs;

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
      scopeNote: 'V2-1 只读阶段由 milestone=V2-1 门禁锁止写入',
    },
    {
      key: 'can_manage_project_policy',
      label: '配置项目可选自动检查',
      granted: capabilities.can_manage_project_policy,
      scopeNote: '仅可调整可选检查，不可关闭平台 4 项必做门禁',
    },
    {
      key: 'can_trigger_emergency_halt',
      label: '触发/解除紧急停用',
      granted: capabilities.can_trigger_emergency_halt,
      scopeNote: '高风险操作，不改写任务已冻结检查规则',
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
    <div className="stack-24" data-testid="view-admin">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">管理中心 · 只读运维与能力门禁</h1>
          <div className="page-meta">
            <span className="badge badge-warn">只读入口 · 运维与安全角色不授予任务业务代办权</span>
            <span className="code-chip">milestone: {milestone}</span>
            <span className="code-chip">roles: {roles.join(', ') || '—'}</span>
          </div>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
          刷新运行态
        </button>
      </div>

      <GuardBanner
        variant="readonly"
        title="权限隔离红线声明（按 /v2/me capabilities 显隐）"
        description={
          hasAnyGovernanceCap
            ? '当前账号具备部分治理模块能力，但在 V2-1 只读阶段所有写治理动作仍保持只读门禁；治理角色与任务业务决定权严格分离。'
            : '当前账号未获授紧急停用、运维安全结束、隔离复查或审计检索专项角色，以下仅展示控制面健康度与会话诊断只读信息。'
        }
      />

      <div className="sub-tabs" role="tablist" aria-label="管理中心视图切换">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'overview'}
          className={`sub-tab ${tab === 'overview' ? 'active' : ''}`}
          onClick={() => setTab('overview')}
        >
          控制面与会话诊断
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'emergency'}
          className={`sub-tab ${tab === 'emergency' ? 'active' : ''}`}
          data-capability-tab="emergency"
          onClick={() => setTab('emergency')}
        >
          紧急停用{capabilities.can_trigger_emergency_halt ? '' : '（无权限）'}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'ops'}
          className={`sub-tab ${tab === 'ops' ? 'active' : ''}`}
          data-capability-tab="ops"
          onClick={() => setTab('ops')}
        >
          预算与节点运维{capabilities.can_verify_ops_safe_stop ? '' : '（无权限）'}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'audit'}
          className={`sub-tab ${tab === 'audit' ? 'active' : ''}`}
          data-capability-tab="audit"
          onClick={() => setTab('audit')}
        >
          脱敏审计与隔离复查
          {capabilities.can_view_audit_logs || capabilities.can_review_quarantine ? '' : '（无权限）'}
        </button>
      </div>

      {tab === 'overview' ? (
        <>
          <section className="flat-section stack-12">
            <div className="section-bar" style={{ marginBottom: 0 }}>
              <h2 className="section-title">控制面与交付内核态（只读）</h2>
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                /v2/health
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
                <div className="kv-k">外部 MCP 依赖</div>
                <div className="kv-v mono">
                  {health ? (health.external_mcp_required ? 'true' : 'false（内置受控执行）') : '—'}
                </div>
                <div className="kv-k">鉴权适配模式</div>
                <div className="kv-v mono">{authSession.mode}</div>
                <div className="kv-k">SSE 实时通道</div>
                <div className="kv-v mono">
                  {sseState}
                  {activeTaskId ? ` · ${activeTaskId}` : ''} · Last-Event-ID: {sseMeta.lastEventId ?? '—'}
                </div>
              </div>
            </div>
          </section>

          <section className="flat-section stack-12" data-testid="capabilities-table">
            <div className="section-bar" style={{ marginBottom: 0 }}>
              <h2 className="section-title">当前会话角色与 6 项能力声明（/v2/me）</h2>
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
      ) : null}

      {tab === 'emergency' ? (
        capabilities.can_trigger_emergency_halt ? (
          <div className="focus-panel stack-12" data-testid="admin-emergency-panel">
            <h2 className="section-title">紧急停用治理（V2-1 只读态）</h2>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              已获授 <span className="mono">can_trigger_emergency_halt</span> 权限。当前里程碑为{' '}
              <span className="mono">{milestone}</span>，写治理入口将在 Wave 1 合并后启用。
            </p>
          </div>
        ) : (
          <GuardBanner
            variant="forbidden"
            code="ROLE_FORBIDDEN"
            title="缺少紧急停用治理权限（can_trigger_emergency_halt）"
            description="仅获授 PROJECT_MANAGER 或 PLATFORM_ADMIN 角色可查看与触发项目级/跨项目紧急停用；内部停用配置已隐藏。"
          />
        )
      ) : null}

      {tab === 'ops' ? (
        capabilities.can_verify_ops_safe_stop ? (
          <div className="focus-panel stack-12" data-testid="admin-ops-panel">
            <h2 className="section-title">预算与节点运维（V2-1 只读态）</h2>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              已获授 <span className="mono">can_verify_ops_safe_stop</span> 权限。节点失联核实与软预算放行写入口将在 Wave 1/2 启用。
            </p>
          </div>
        ) : (
          <GuardBanner
            variant="forbidden"
            code="ROLE_FORBIDDEN"
            title="缺少节点运维与安全结束核实权限（can_verify_ops_safe_stop）"
            description="仅获授 OPS 或 PLATFORM_ADMIN 专项角色可查看受控节点内部拓扑与提交安全结束证明。"
          />
        )
      ) : null}

      {tab === 'audit' ? (
        capabilities.can_view_audit_logs || capabilities.can_review_quarantine ? (
          <div className="focus-panel stack-12" data-testid="admin-audit-panel">
            <h2 className="section-title">脱敏审计与隔离原件复查（V2-1 只读态）</h2>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              当前授权：审计检索{' '}
              <span className="mono">{String(capabilities.can_view_audit_logs)}</span> · 隔离复查{' '}
              <span className="mono">{String(capabilities.can_review_quarantine)}</span>。原件复查严格执行非本人且非本轮开发者隔离。
            </p>
          </div>
        ) : (
          <GuardBanner
            variant="forbidden"
            code="ROLE_FORBIDDEN"
            title="缺少脱敏审计检索或独立安全复查权限"
            description="需具备 can_view_audit_logs 或 can_review_quarantine 能力方可进入对应治理视图；普通开发身份严禁访问隔离原件。"
          />
        )
      ) : null}
    </div>
  );
}
