import { useState } from 'react';
import type { ApiError } from '../api/errors';
import type {
  DeliveryRepoItem,
  OpenDecision,
  TaskDetailCore,
  TaskRevisionDetail,
} from '../api/types';
import type {
  DeliveryPreflightResponse,
  ExecutionControlState,
  SimulateDeliveryRequest,
  SimulateDeliveryResponse,
} from '../api/wave2Types';
import { GuardBanner } from './GuardBanner';

export interface DeliveryPreflightPanelProps {
  task: TaskDetailCore;
  revision: TaskRevisionDetail | null;
  decision: OpenDecision | null;
  repositories: DeliveryRepoItem[];
  executionControl?: ExecutionControlState | null;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onRunPreflight: () => Promise<DeliveryPreflightResponse>;
  onExecuteSimulation: (body: SimulateDeliveryRequest) => Promise<SimulateDeliveryResponse>;
  onConfirmNoopClose?: () => Promise<void>;
}

/**
 * F-28 / F-30 模拟 / F-38 整单交付只读预检、binding_hash 漂移阻塞、靛紫模拟交付隔离与非成功终态台账
 */
export function DeliveryPreflightPanel({
  task,
  revision,
  decision,
  repositories,
  executionControl,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onRunPreflight,
  onExecuteSimulation,
  onConfirmNoopClose,
}: DeliveryPreflightPanelProps) {
  const [preflight, setPreflight] = useState<DeliveryPreflightResponse | null>(null);
  const [simResult, setSimResult] = useState<SimulateDeliveryResponse | null>(null);
  const [expandHash, setExpandHash] = useState(false);

  const disabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;
  const deliveryMode = (
    preflight?.delivery_mode ??
    revision?.delivery_mode ??
    (repositories.some((r) => r.mode === 'SIMULATION') ? 'SIMULATION' : 'REAL')
  ).toUpperCase();
  const isSimulationMode = deliveryMode === 'SIMULATION';
  const allPlannedNoop =
    repositories.length > 0 && repositories.every((r) => r.action_kind === 'PLANNED_NOOP');
  const terminal = executionControl?.terminal_closure ?? null;

  const expectedHash = preflight?.expected_binding_hash ?? decision?.binding_hash ?? '';
  const hasBindingDrift = Boolean(
    preflight && expectedHash && preflight.binding_hash !== expectedHash,
  );

  const handleRunPreflight = async () => {
    const res = await onRunPreflight();
    setPreflight(res);
  };

  const handleSimulateDelivery = async () => {
    if (!preflight || hasBindingDrift || !preflight.ready) return;
    const res = await onExecuteSimulation({
      expected_state_version: task.state_version,
      decision_id: decision?.id ?? `DEC-SIM-${task.id}`,
      preflight_id: preflight.preflight_id,
      binding_hash: preflight.binding_hash,
    });
    setSimResult(res);
  };

  return (
    <div className="stack-16" data-testid="delivery-preflight-panel">
      {/* 靛紫模拟交付强隔离横幅 */}
      {isSimulationMode ? (
        <GuardBanner
          variant="simulation"
          title="模拟交付 · 物理零远端写入 · 不产生真实 MR · 不进入正式验收"
          description="当前任务运行于 V2-2 模拟交付隔离态（DryRunDeliveryAdapter）：确认执行后物理远端写入恒为 0，不会向代码托管平台推送分支或创建真实 MR，也不会计入正式成功交付。"
          testId="simulation-isolation-banner"
        />
      ) : (
        <GuardBanner
          variant="partial"
          title="正式交付能力待 V2-3 启用（严禁降级为模拟完成）"
          description="本任务声明为 REAL 正式交付模式；V2-2 阶段不开放真实远端 Git 写入，检查通过后将保持待交付阻塞，绝不伪造模拟成功或真实 MR。"
          testId="real-delivery-v23-block-banner"
        />
      )}

      {/* 终态台账展示（PLANNED_NOOP / 已取消结案 / 失败结案） */}
      {terminal ? (
        <section
          className={`focus-panel ${terminal.kind === 'FAILED' ? 'bar-danger' : 'bar-warn'} stack-8`}
          data-testid="terminal-ledger-card"
        >
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <h3 className="subsection-title">非成功 / 无需改动终态台账</h3>
              <span className="badge badge-warn">{terminal.kind}</span>
              <span className="badge badge-neutral">不计入成功交付 · 无真实 MR</span>
            </div>
            {terminal.closed_at ? (
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                {terminal.closed_at}
              </span>
            ) : null}
          </div>
          <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            结案原因：{terminal.reason}
          </div>
        </section>
      ) : null}

      {/* 全仓无需改动结案提示 */}
      {allPlannedNoop ? (
        <div
          className="focus-panel bar-ok stack-8"
          data-testid="planned-noop-summary-card"
        >
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <h3 className="subsection-title">全仓无需改动（PLANNED_NOOP · 无空 MR 占位）</h3>
            <span className="badge badge-ok">基线干净</span>
          </div>
          <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            全部关联仓库均为只读联调或无需改动，不会创建空 MR 占位。
          </div>
          {decision?.decision_type === 'NOOP_CLOSE_CONFIRM' && onConfirmNoopClose ? (
            <div>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                data-testid="confirm-noop-close-btn"
                disabled={disabled}
                onClick={() => void onConfirmNoopClose()}
              >
                确认无需改动并结案（无空 MR）
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* 整单交付只读预检清单 */}
      <section
        className={`focus-panel ${hasBindingDrift ? 'bar-danger' : isSimulationMode ? 'bar-sim' : 'bar-accent'} stack-12`}
        aria-label="整单交付只读预检清单"
      >
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div>
            <h2 className="section-title">整单交付只读预检与绑定指纹核验</h2>
            <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              POST /v2/tasks/{task.id}/delivery-preflight（只读核验，零远端写入）
            </div>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="run-delivery-preflight-btn"
            disabled={disabled}
            onClick={() => void handleRunPreflight()}
          >
            {writeBusy ? '正在预检...' : preflight ? '重新执行只读预检' : '执行整单交付只读预检'}
          </button>
        </div>

        {writeError ? (
          <div
            className="callout-strip"
            data-testid="preflight-error-box"
            style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
          >
            <span className="code-chip" style={{ marginRight: 6 }}>
              {writeError.code}
            </span>
            {writeError.userMessage}
          </div>
        ) : null}

        {preflight ? (
          <div className="stack-12" data-testid="preflight-result-box">
            {/* binding_hash 漂移阻塞态 */}
            {hasBindingDrift ? (
              <div
                className="callout-strip stack-8"
                role="alert"
                data-testid="binding-hash-drift-alert"
                style={{
                  background: 'var(--danger-soft)',
                  color: 'var(--danger)',
                  border: '1px solid var(--danger-border)',
                }}
              >
                <div style={{ fontWeight: 600 }}>
                  ✕ 检测到 binding_hash 绑定指纹漂移 · 已锁止交付提交（APPROVAL_BINDING_INVALIDATED）
                </div>
                <div className="kv-list">
                  <div className="kv-k">期望绑定指纹</div>
                  <div className="kv-v mono" data-testid="expected-binding-hash">
                    {expectedHash}
                  </div>
                  <div className="kv-k">实际预检指纹</div>
                  <div className="kv-v mono" data-testid="actual-binding-hash">
                    {preflight.binding_hash}
                  </div>
                </div>
                <div style={{ fontSize: 12 }}>
                  受测提交、目标分支 Head 或权限状态已发生变化，请点击「重新执行只读预检」刷新绑定后再确认。
                </div>
              </div>
            ) : (
              <div className="kv-list">
                <div className="kv-k">预检编号</div>
                <div className="kv-v mono">{preflight.preflight_id}</div>
                <div className="kv-k">绑定指纹</div>
                <div className="kv-v" style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <span className="code-chip" data-testid="preflight-binding-hash">
                    {expandHash ? preflight.binding_hash : `${preflight.binding_hash.slice(0, 24)}...`}
                  </span>
                  <button
                    type="button"
                    className="btn btn-subtle btn-sm"
                    onClick={() => setExpandHash((v) => !v)}
                  >
                    {expandHash ? '收起指纹' : '展开完整指纹'}
                  </button>
                </div>
                <div className="kv-k">预检有效期</div>
                <div className="kv-v mono">{preflight.expires_at}</div>
              </div>
            )}

            {/* 5 项硬门禁核验 */}
            <ul className="check-list" data-testid="preflight-checks-list">
              <li className="check-row">
                <span>自动化测试全部通过</span>
                <span className={preflight.checks_summary.automated_test === 'PASS' ? 'st-ok' : 'st-danger'}>
                  {preflight.checks_summary.automated_test === 'PASS' ? '✓ 通过' : preflight.checks_summary.automated_test}
                </span>
              </li>
              <li className="check-row">
                <span>独立 Agent 审查通过</span>
                <span className={preflight.checks_summary.independent_review === 'PASS' ? 'st-ok' : 'st-danger'}>
                  {preflight.checks_summary.independent_review === 'PASS' ? '✓ 通过' : preflight.checks_summary.independent_review}
                </span>
              </li>
              <li className="check-row">
                <span>项目可选检查通过</span>
                <span className={preflight.checks_summary.optional_checks === 'PASS' ? 'st-ok' : 'st-danger'}>
                  {preflight.checks_summary.optional_checks === 'PASS' ? '✓ 通过' : preflight.checks_summary.optional_checks}
                </span>
              </li>
              <li className="check-row">
                <span>脱敏隔离原件无阻塞</span>
                <span className={!preflight.checks_summary.quarantine_blocked ? 'st-ok' : 'st-danger'}>
                  {!preflight.checks_summary.quarantine_blocked ? '✓ 无阻塞原件' : '✕ 存在未放行隔离原件'}
                </span>
              </li>
              <li className="check-row">
                <span>本人全仓交付权限核验</span>
                <span className={preflight.checks_summary.owner_permissions_ok ? 'st-ok' : 'st-danger'}>
                  {preflight.checks_summary.owner_permissions_ok ? '✓ 权限齐全' : '✕ 缺仓权限阻塞'}
                </span>
              </li>
            </ul>

            {/* 逐仓预检表 */}
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>仓库</th>
                    <th>交付动作</th>
                    <th>受测提交</th>
                    <th>目标分支 / 冻结 Head</th>
                    <th>交付权限</th>
                  </tr>
                </thead>
                <tbody>
                  {preflight.repositories.map((repo) => (
                    <tr key={repo.repo_key}>
                      <td className="mono">
                        <strong>{repo.repo_key}</strong>
                      </td>
                      <td>
                        <span className={repo.action_kind === 'PLANNED_NOOP' ? 'st-muted' : 'st-sim'}>
                          {repo.action_kind === 'PLANNED_NOOP' ? '无需改动（无空 MR）' : repo.action_kind}
                        </span>
                      </td>
                      <td className="mono">{repo.tested_commit}</td>
                      <td className="mono">
                        {repo.target_branch} @ {repo.frozen_target_head}
                      </td>
                      <td>
                        <span className={repo.has_delivery_permission ? 'st-ok' : 'st-danger'}>
                          {repo.has_delivery_permission ? '✓ 有权限' : '✕ 缺权限'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {preflight.blocking_items.length > 0 ? (
              <div className="callout-strip" style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}>
                预检阻塞项：{preflight.blocking_items.join('；')}
              </div>
            ) : null}

            {/* 模拟交付确认主按钮（靛紫 --sim） */}
            {isSimulationMode ? (
              <div>
                <button
                  type="button"
                  className="btn btn-sim btn-sm"
                  data-testid="execute-simulation-delivery-btn"
                  disabled={disabled || hasBindingDrift || !preflight.ready}
                  onClick={() => void handleSimulateDelivery()}
                >
                  {writeBusy ? '正在执行模拟交付...' : '确认执行模拟交付（物理零远端写入）'}
                </button>
              </div>
            ) : null}
          </div>
        ) : (
          <div className="empty-state">
            点击上方「执行整单交付只读预检」核对 5 项硬门禁、逐仓交付权限与 <span className="mono">binding_hash</span> 绑定指纹。
          </div>
        )}
      </section>

      {/* 模拟交付执行回执台账（强不变量展示） */}
      {simResult ? (
        <section
          className="focus-panel bar-sim stack-12"
          data-testid="simulation-delivery-result"
          aria-label="模拟交付结果台账"
        >
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className="badge badge-sim">SIMULATION · 模拟交付完成</span>
              <span className="code-chip">{simResult.delivery_id}</span>
            </div>
            <span className="mono st-sim" style={{ fontSize: 12 }}>
              real_remote_writes = {simResult.real_remote_writes}
            </span>
          </div>
          <div style={{ fontSize: 13, color: 'var(--sim)', fontWeight: 500 }}>{simResult.notice}</div>
          <div className="kv-list">
            <div className="kv-k">物理远端写入</div>
            <div className="kv-v mono">{simResult.real_remote_writes}（物理零远端写入）</div>
            <div className="kv-k">进入正式验收</div>
            <div className="kv-v mono">{String(simResult.can_enter_acceptance)}（不进入正式验收）</div>
            <div className="kv-k">计入成功交付</div>
            <div className="kv-v mono">{String(simResult.counts_as_success)}（仅模拟验证）</div>
          </div>
        </section>
      ) : null}
    </div>
  );
}
