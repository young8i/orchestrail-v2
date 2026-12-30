import { useState } from 'react';
import type { ApiError } from '../api/errors';
import type { DeliveryRepoItem, OpenDecision, TaskDetailCore } from '../api/types';
import type { DeliveryPreflightResponse } from '../api/wave2Types';
import type {
  RealDeliveryExecuteRequest,
  RealDeliveryExecuteResponse,
  StopDeliveryRequest,
  StopDeliveryResponse,
} from '../api/wave3Types';
import type { ResolveDecisionResponse } from '../api/writeTypes';
import { CountdownClock } from './CountdownClock';
import { hasPreviousMrBlocking } from './PreviousMrBranchCards';

export interface RealDeliveryConfirmPanelProps {
  task: TaskDetailCore;
  decision: OpenDecision | null;
  preflight: DeliveryPreflightResponse | null;
  repositories: DeliveryRepoItem[];
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onConfirmRealDecision?: (payload: {
    preflight_id: string;
    binding_hash: string;
  }) => Promise<ResolveDecisionResponse | void>;
  onExecuteRealDelivery?: (body: RealDeliveryExecuteRequest) => Promise<RealDeliveryExecuteResponse>;
  onStopDelivery?: (deliveryId: string, body: StopDeliveryRequest) => Promise<StopDeliveryResponse>;
  onRebuildPreflight: () => Promise<void>;
  onRefreshState?: () => Promise<void>;
}

/**
 * 真实交付强绑定确认与执行控制面板（F-28~F-31、V2-019、对齐 8727f1b）：
 * - 先 resolve(CONFIRM_REAL_DELIVERY) 获取最新 state_version，再以该版本执行 deliveries/execute，彻底消除 409；
 * - 严禁跳过确认直接 execute；已签批 APPROVED_PENDING_EXEC 态可复用服务端持久化的绑定 ID 继续执行；
 * - 工程钴蓝（--accent）主路径，显著承诺「本平台绝不自动合并」且全屏零自动合并按钮。
 */
export function RealDeliveryConfirmPanel({
  task,
  decision,
  preflight,
  repositories,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onConfirmRealDecision,
  onExecuteRealDelivery,
  onStopDelivery,
  onRebuildPreflight,
  onRefreshState,
}: RealDeliveryConfirmPanelProps) {
  const [execResult, setExecResult] = useState<RealDeliveryExecuteResponse | null>(null);
  const [confirmedDeliveryId, setConfirmedDeliveryId] = useState<string | null>(null);
  const [confirmedExpiresAt, setConfirmedExpiresAt] = useState<string | null>(null);
  const [confirmedStateVersion, setConfirmedStateVersion] = useState<number | null>(null);
  const [showStopForm, setShowStopForm] = useState(false);
  const [stopReason, setStopReason] = useState('');
  const [stopErr, setStopErr] = useState<string | null>(null);

  const disabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;

  const expectedHash =
    preflight?.expected_binding_hash ?? decision?.binding_hash ?? task.delivery_binding_hash ?? '';
  const hasBindingDrift = Boolean(
    preflight && expectedHash && preflight.binding_hash !== expectedHash,
  );
  const hasPrevMrBlock = Boolean(preflight && hasPreviousMrBlocking(preflight.repositories));
  const hasWriteUnknown = repositories.some(
    (r) => r.repo_status === 'WRITE_UNKNOWN' || r.repo_status === 'UNKNOWN',
  );
  const hasInFlight = repositories.some((r) => r.repo_status === 'IN_FLIGHT');

  const isOpenRealDecision =
    decision?.decision_type === 'DELIVERY_CONFIRM_REAL' ||
    decision?.decision_type === 'DELIVERY_CONFIRM';
  const hasApprovedPendingExec =
    !isOpenRealDecision &&
    (task.delivery_status === 'APPROVED_PENDING_EXEC' || Boolean(confirmedDeliveryId)) &&
    Boolean(
      (task.delivery_decision_id ?? preflight?.decision_id) &&
        (task.delivery_preflight_id ?? preflight?.preflight_id) &&
        (task.delivery_binding_hash ?? preflight?.binding_hash),
    );

  // 严格使用服务端返回的 decision_id / preflight_id / binding_hash，严禁前端自造 ID
  const resolvedDecisionId =
    (isOpenRealDecision ? decision?.id : null) ??
    preflight?.decision_id ??
    task.delivery_decision_id ??
    null;
  const resolvedPreflightId = preflight?.preflight_id ?? task.delivery_preflight_id ?? null;
  const resolvedBindingHash =
    preflight?.binding_hash ?? task.delivery_binding_hash ?? decision?.binding_hash ?? null;

  const activeDeliveryId =
    confirmedDeliveryId ??
    execResult?.delivery_id ??
    task.active_delivery_id ??
    repositories.find((r) => r.delivery_id)?.delivery_id ??
    null;

  const approvalExpiresAt =
    confirmedExpiresAt ??
    preflight?.expires_at ??
    task.approval_expires_at ??
    decision?.expires_at ??
    null;
  const activeChangeRepos = (preflight?.repositories ?? repositories).filter(
    (r) => r.action_kind !== 'PLANNED_NOOP',
  );
  const activeChangeCount = activeChangeRepos.length;
  const singleRepoKey = activeChangeCount === 1 ? activeChangeRepos[0]?.repo_key ?? null : null;

  const isApprovalExpiredErr = writeError?.code === 'APPROVAL_EXPIRED_24H';
  const isTargetAdvancedErr = writeError?.code === 'TARGET_BRANCH_ADVANCED';
  const isStopNeedsReconcileErr = writeError?.code === 'STOP_REQUIRES_RECONCILIATION';
  const isRealNotEnabledErr = writeError?.code === 'REAL_DELIVERY_NOT_ENABLED';

  const canResolveAndExecute =
    !disabled &&
    !hasBindingDrift &&
    !hasPrevMrBlock &&
    !hasWriteUnknown &&
    !hasInFlight &&
    Boolean(resolvedDecisionId && resolvedPreflightId && resolvedBindingHash) &&
    ((isOpenRealDecision && Boolean(preflight?.ready) && Boolean(onConfirmRealDecision)) ||
      hasApprovedPendingExec);

  const handleConfirmAndExecute = async () => {
    if (!canResolveAndExecute || !resolvedDecisionId || !resolvedPreflightId || !resolvedBindingHash) {
      return;
    }
    let nextStateVersion = confirmedStateVersion ?? task.state_version;
    if (isOpenRealDecision) {
      if (!onConfirmRealDecision) return;
      const resolved = await onConfirmRealDecision({
        preflight_id: resolvedPreflightId,
        binding_hash: resolvedBindingHash,
      });
      if (!resolved || typeof resolved.state_version !== 'number') {
        return;
      }
      nextStateVersion = resolved.state_version;
      setConfirmedStateVersion(resolved.state_version);
      if (resolved.delivery_id) setConfirmedDeliveryId(resolved.delivery_id);
      if (resolved.expires_at) setConfirmedExpiresAt(resolved.expires_at);
    }

    if (onExecuteRealDelivery) {
      const exec = await onExecuteRealDelivery({
        expected_state_version: nextStateVersion,
        decision_id: resolvedDecisionId,
        preflight_id: resolvedPreflightId,
        binding_hash: resolvedBindingHash,
        resume_missing_only: false,
      });
      setExecResult(exec);
      setConfirmedDeliveryId(exec.delivery_id);
      setConfirmedStateVersion(exec.state_version);
    }
  };

  const handleConfirmOnly = async () => {
    if (!isOpenRealDecision || !onConfirmRealDecision || !resolvedPreflightId || !resolvedBindingHash || !canResolveAndExecute) {
      return;
    }
    const resolved = await onConfirmRealDecision({
      preflight_id: resolvedPreflightId,
      binding_hash: resolvedBindingHash,
    });
    if (resolved) {
      if (typeof resolved.state_version === 'number') setConfirmedStateVersion(resolved.state_version);
      if (resolved.delivery_id) setConfirmedDeliveryId(resolved.delivery_id);
      if (resolved.expires_at) setConfirmedExpiresAt(resolved.expires_at);
    }
  };

  const handleStopBeforeWrite = async () => {
    if (!activeDeliveryId || !onStopDelivery || disabled) return;
    if (!stopReason.trim()) {
      setStopErr('请填写停止本轮真实交付的原因（将留存批准与停止记录）。');
      return;
    }
    setStopErr(null);
    const res = await onStopDelivery(activeDeliveryId, {
      expected_state_version: confirmedStateVersion ?? task.state_version,
      reason: stopReason.trim(),
    });
    setConfirmedStateVersion(res.state_version);
    setShowStopForm(false);
    setStopReason('');
  };

  return (
    <section
      className="focus-panel bar-accent stack-12"
      data-testid="real-delivery-confirm-panel"
      aria-label="真实交付确认与执行控制"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <span className="badge badge-accent" data-testid="real-mode-badge">
            真实受控交付
          </span>
          <CountdownClock kind="approval" expiresAt={approvalExpiresAt} testId="approval-24h-clock" />
        </div>
        {preflight?.reused_checks_from_stop_or_expiry ? (
          <span className="badge badge-ok" data-testid="reused-checks-badge">
            ✓ 沿用有效测试与独立审查证据
          </span>
        ) : null}
      </div>

      <div
        className="delivery-safety-note"
        data-testid="no-auto-merge-commitment"
      >
        本平台绝不自动合并：
        {preflight?.no_auto_merge_notice ??
          '仅向获准内部 GitLab 推送受测分支并创建或更新 MR，绝不执行代码合并与生产发布。'}
      </div>

      {isRealNotEnabledErr ? (
        <div className="callout-strip" role="alert" data-testid="real-delivery-not-enabled-alert" style={{ background: 'var(--danger-soft)', color: 'var(--danger)', border: '1px solid var(--danger-border)' }}>
          <strong>422 REAL_DELIVERY_NOT_ENABLED：</strong>项目尚未开启 <span className="mono">real_delivery_allowed</span> 或缺少本人 GitLab 映射 / D2 权限核验，将保持待交付阻塞，绝不静默降级为模拟完成。
        </div>
      ) : null}

      {isApprovalExpiredErr ? (
        <div className="callout-strip stack-8" role="alert" data-testid="approval-expired-alert" style={{ background: 'var(--danger-soft)', color: 'var(--danger)', border: '1px solid var(--danger-border)' }}>
          <div>
            <strong>批准已过期（APPROVAL_EXPIRED_24H）</strong>
            {writeError?.details?.expired_at ? ` · 截止 ${writeError.details.expired_at}` : ''}
          </div>
          <div>
            <button type="button" className="btn btn-secondary btn-sm" disabled={disabled} onClick={() => void onRebuildPreflight()}>
              重新预检并生成交付待办
            </button>
          </div>
        </div>
      ) : null}

      {isTargetAdvancedErr ? (
        <div className="callout-strip stack-8" role="alert" data-testid="target-branch-advanced-alert" style={{ background: 'var(--warn-soft)', color: 'var(--warn)', border: '1px solid var(--warn-border)' }}>
          <div>
            <strong>目标分支 Head 已前进（TARGET_BRANCH_ADVANCED）</strong> · 仓库{' '}
            <span className="mono">{writeError?.details?.repo_key ?? '目标仓'}</span>
          </div>
          <div className="mono" style={{ fontSize: 12 }}>
            冻结目标 Head: {writeError?.details?.frozen_target_head ?? '—'} → 远端最新 Head:{' '}
            {writeError?.details?.current_target_head ?? '—'}
          </div>
          {onRefreshState ? (
            <div>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => void onRefreshState()}>
                刷新最新状态并按影响处理
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      {isStopNeedsReconcileErr ? (
        <div className="callout-strip" role="alert" data-testid="stop-requires-reconcile-alert" style={{ background: 'var(--warn-soft)', color: 'var(--warn)', border: '1px solid var(--warn-border)' }}>
          已有仓库发出外部写入或状态不明（STOP_REQUIRES_RECONCILIATION）：已暂停后续仓库写入，请先在下方向已发出仓库执行「只读对账」，绝不按未写入处理。
        </div>
      ) : null}

      {preflight && !isOpenRealDecision && !hasApprovedPendingExec ? (
        <div className="callout-strip" data-testid="missing-real-decision-id-notice">
          当前缺少有效的服务端交付确认待办（严禁跳过确认直接执行或前端自造 ID），请先刷新或点击「重建预检绑定」。
        </div>
      ) : null}

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          data-testid="execute-real-delivery-btn"
          disabled={!canResolveAndExecute}
          onClick={() => void handleConfirmAndExecute()}
        >
          {writeBusy
            ? '正在执行受控真实交付...'
            : hasApprovedPendingExec
              ? singleRepoKey
                ? `执行已批准真实交付（${singleRepoKey}）`
                : `执行已批准真实交付（${activeChangeCount || 1} 个仓库）`
              : singleRepoKey
                ? `确认真实交付 ${singleRepoKey} 并生成 MR`
                : `确认真实交付 ${activeChangeCount || 1} 个仓库并生成 MR`}
        </button>

        {isOpenRealDecision && onConfirmRealDecision ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="approve-real-only-btn"
            disabled={!canResolveAndExecute}
            onClick={() => void handleConfirmOnly()}
          >
            仅签署 24h 交付批准（暂缓推送）
          </button>
        ) : null}

        {activeDeliveryId &&
        onStopDelivery &&
        task.delivery_status !== 'ALL_VERIFIED' &&
        task.delivery_status !== 'STOPPED_BEFORE_WRITE' &&
        task.delivery_status !== 'PARTIAL_TERMINATED' ? (
          <button
            type="button"
            className="btn btn-danger-outline btn-sm"
            data-testid="open-stop-before-write-btn"
            disabled={disabled || hasWriteUnknown}
            onClick={() => setShowStopForm((v) => !v)}
          >
            首次写入前停止本轮交付
          </button>
        ) : null}
      </div>

      {showStopForm ? (
        <div className="callout-strip stack-8" data-testid="stop-before-write-form">
          <label htmlFor="stop-delivery-reason" className="field-label">
            停止原因（必填；仅当服务端原子核实 0 仓发出写入时可中止）
          </label>
          <textarea
            id="stop-delivery-reason"
            className="input"
            rows={2}
            data-testid="stop-delivery-reason-input"
            value={stopReason}
            onChange={(e) => setStopReason(e.target.value)}
            placeholder="例如：发现目标服务配置项需先人工复核"
          />
          {stopErr ? <div className="field-error">{stopErr}</div> : null}
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              data-testid="confirm-stop-before-write-btn"
              disabled={disabled}
              onClick={() => void handleStopBeforeWrite()}
            >
              确认停止本轮真实交付
            </button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowStopForm(false)}>
              取消
            </button>
          </div>
        </div>
      ) : null}

      {execResult ? (
        <div
          className="callout-strip stack-8"
          data-testid="real-delivery-result-summary"
          style={{ background: 'var(--ok-soft)', border: '1px solid var(--ok-border)' }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
            <span className="st-ok">
              交付批次 <span className="mono">{execResult.delivery_id}</span> · 状态{' '}
              <span className="mono">{execResult.delivery_status}</span>
            </span>
            <span className="mono" style={{ fontSize: 12 }}>
              real_remote_writes = {execResult.real_remote_writes}
            </span>
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            {execResult.can_enter_acceptance
              ? '全部必要 MR 已核实一致，三合一用户验收工作区已激活（请切换至「三合一验收」页签核对并验收）。'
              : '存在尚未核实或需对账仓库，暂不可进入验收。'}
          </div>
        </div>
      ) : null}
    </section>
  );
}
