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
import { DeliveryPreflightDetails } from './DeliveryPreflightDetails';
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
  onRunPreflight: (expectedStateVersion?: number) => Promise<DeliveryPreflightResponse>;
  onExecuteSimulation: (body: SimulateDeliveryRequest) => Promise<SimulateDeliveryResponse>;
  onConfirmNoopClose?: () => Promise<void>;
  onRefreshState?: () => Promise<void>;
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
  onRefreshState,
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

  const preflightAllNoop = Boolean(
    preflight &&
      preflight.repositories.length > 0 &&
      preflight.repositories.every((r) => r.action_kind === 'PLANNED_NOOP'),
  );
  const showNoopCard =
    decision?.decision_type === 'NOOP_CLOSE_CONFIRM' ||
    preflightAllNoop ||
    (repositories.length > 0 && repositories.every((r) => r.action_kind === 'PLANNED_NOOP'));

  const terminal = executionControl?.terminal_closure ?? null;
  const expectedHash = preflight?.expected_binding_hash ?? decision?.binding_hash ?? '';
  const hasBindingDrift = Boolean(
    preflight && expectedHash && preflight.binding_hash !== expectedHash,
  );
  const isBindingInvalidatedErr = writeError?.code === 'APPROVAL_BINDING_INVALIDATED';

  // 严格使用服务端返回的 decision_id，严禁前端构造 DEC-SIM-*
  const resolvedDecisionId =
    preflight?.decision_id ??
    (decision?.decision_type === 'DELIVERY_CONFIRM_SIMULATION' ? decision.id : null);
  const effectiveStateVersion = preflight?.state_version ?? task.state_version;

  const handleReadPreflight = async () => {
    setPreflight(await onRunPreflight());
  };

  const handleRebuildPreflight = async () => {
    setPreflight(await onRunPreflight(task.state_version));
  };

  const handleSimulateDelivery = async () => {
    if (!preflight || hasBindingDrift || !preflight.ready || !resolvedDecisionId) return;
    setSimResult(
      await onExecuteSimulation({
        expected_state_version: effectiveStateVersion,
        decision_id: resolvedDecisionId,
        preflight_id: preflight.preflight_id,
        binding_hash: preflight.binding_hash,
      }),
    );
  };

  return (
    <div className="stack-16" data-testid="delivery-preflight-panel">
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
          <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>结案原因：{terminal.reason}</div>
        </section>
      ) : null}

      {showNoopCard ? (
        <div className="focus-panel bar-ok stack-8" data-testid="planned-noop-summary-card">
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <h3 className="subsection-title">全仓无需改动（PLANNED_NOOP · 无空 MR 占位）</h3>
            <span className="badge badge-ok">基线干净</span>
          </div>
          <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            全部关联仓库均为只读联调或基线已满足目标，不写入虚构交付行，不创建空 MR 占位。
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

      <section
        className={`focus-panel ${hasBindingDrift || isBindingInvalidatedErr ? 'bar-danger' : isSimulationMode ? 'bar-sim' : 'bar-accent'} stack-12`}
        aria-label="整单交付只读预检清单"
      >
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div>
            <h2 className="section-title">整单交付只读预检与绑定指纹核验</h2>
            <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              POST /v2/tasks/{task.id}/delivery-preflight（读取传 {'{}'}，过期/重建传 expected_state_version）
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              data-testid="run-delivery-preflight-btn"
              disabled={disabled}
              onClick={() => void handleReadPreflight()}
            >
              {writeBusy ? '正在预检...' : preflight ? '重新执行只读预检' : '执行整单交付只读预检'}
            </button>
            <button
              type="button"
              className="btn btn-subtle btn-sm"
              data-testid="rebuild-delivery-preflight-btn"
              disabled={disabled}
              onClick={() => void handleRebuildPreflight()}
            >
              重建预检绑定（v{task.state_version}）
            </button>
          </div>
        </div>

        {writeError ? (
          <div
            className="callout-strip stack-8"
            data-testid="preflight-error-box"
            style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
          >
            <div>
              <span className="code-chip" style={{ marginRight: 6 }}>
                {writeError.code}
              </span>
              {writeError.userMessage}
            </div>
            {isBindingInvalidatedErr ? (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <span style={{ fontSize: 12 }}>
                  绑定已失效或过期，请先刷新任务权威状态再点击「重建预检绑定」。
                </span>
                {onRefreshState ? (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    data-testid="binding-invalidated-refresh-btn"
                    onClick={() => void onRefreshState()}
                  >
                    重读任务最新状态
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}

        {preflight ? (
          <>
            <DeliveryPreflightDetails
              preflight={preflight}
              expectedHash={expectedHash}
              hasBindingDrift={hasBindingDrift}
              resolvedDecisionId={resolvedDecisionId}
              expandHash={expandHash}
              onToggleExpandHash={() => setExpandHash((v) => !v)}
            />
            {isSimulationMode && !resolvedDecisionId ? (
              <div className="callout-strip" data-testid="missing-server-decision-id-notice">
                当前预检未绑定服务端 <span className="mono">decision_id</span>（严禁前端构造{' '}
                <span className="mono">DEC-SIM-*</span>），请点击「重建预检绑定」生成有效待办后再提交模拟交付。
              </div>
            ) : null}
            {isSimulationMode ? (
              <div>
                <button
                  type="button"
                  className="btn btn-sim btn-sm"
                  data-testid="execute-simulation-delivery-btn"
                  disabled={disabled || hasBindingDrift || !preflight.ready || !resolvedDecisionId}
                  onClick={() => void handleSimulateDelivery()}
                >
                  {writeBusy ? '正在执行模拟交付...' : '确认执行模拟交付（物理零远端写入）'}
                </button>
              </div>
            ) : null}
          </>
        ) : (
          <div className="empty-state">
            点击上方「执行整单交付只读预检」核对 5 项硬门禁、逐仓交付权限与 <span className="mono">binding_hash</span> 绑定指纹；过期后点击「重建预检绑定」。
          </div>
        )}
      </section>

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
