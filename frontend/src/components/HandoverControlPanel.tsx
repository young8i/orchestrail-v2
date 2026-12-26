import { useState } from 'react';
import type { ApiError } from '../api/errors';
import type { TaskDetailCore } from '../api/types';
import type {
  HandoverRequestBody,
  HandoverReturnBody,
  HandoverState,
} from '../api/wave2Types';
import {
  InHandoverStatePanel,
  ReturnConflictStatePanel,
} from './HandoverActivePanels';

export interface HandoverControlPanelProps {
  task: TaskDetailCore;
  handover: HandoverState;
  executionPhase?: string | null;
  fixRoundsUsed: number;
  fixRoundsLimit: number;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onRequestHandover: (body: HandoverRequestBody) => Promise<void>;
  onReturnHandover: (body: HandoverReturnBody) => Promise<void>;
  onRefreshState: () => Promise<void>;
}

/**
 * F-16 本人代码接手与交还四态强互斥面板：
 * 同一时刻严格仅呈现唯一当前态，绝不并列混淆按钮：
 * 1. AVAILABLE（请求接手态）
 * 2. WAITING_AGENT_STOP（等待 Agent 全单停写态）
 * 3. IN_HANDOVER（接手中态）
 * 4. RETURN_CONFLICT（交还差异核对与冲突处理态）
 */
export function HandoverControlPanel({
  task,
  handover,
  executionPhase,
  fixRoundsUsed,
  fixRoundsLimit,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onRequestHandover,
  onReturnHandover,
  onRefreshState,
}: HandoverControlPanelProps) {
  const defaultRepos = handover.allowed_repos ?? handover.repo_keys ?? [];
  const [selectedRepos, setSelectedRepos] = useState<string[]>(defaultRepos);
  const [requestReason, setRequestReason] = useState('');
  const [returnFallbackToHandover, setReturnFallbackToHandover] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const baseDisabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;
  const fixExhausted = fixRoundsLimit > 0 && fixRoundsUsed >= fixRoundsLimit;

  const isReturningPhase =
    handover.status === 'RETURNING' ||
    (executionPhase ?? '').toUpperCase() === 'RETURNING';

  const effectiveStatus = isReturningPhase
    ? 'RETURNING'
    : handover.status === 'RETURN_CONFLICT' && returnFallbackToHandover
      ? 'IN_HANDOVER'
      : handover.status;

  const conflictErrorBox = writeError ? (
    <div
      className="callout-strip stack-8"
      data-testid="handover-error-box"
      style={{
        background: 'var(--danger-soft)',
        color: 'var(--danger)',
        border: '1px solid var(--danger-border)',
      }}
    >
      <div style={{ fontWeight: 600 }}>
        <span className="code-chip" style={{ marginRight: 6 }}>
          {writeError.code}
        </span>
        {writeError.userMessage}
      </div>
      <div style={{ fontSize: 12 }}>{writeError.guidance}</div>
      {writeError.isVersionConflict ? (
        <div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="handover-conflict-refresh-btn"
            onClick={() => void onRefreshState()}
          >
            刷新最新权威状态重核
          </button>
        </div>
      ) : null}
    </div>
  ) : null;

  // 过渡态：交还差异核对中（RETURNING，严禁继续改码且不暴露工作区路径）
  if (effectiveStatus === 'RETURNING') {
    return (
      <section
        className="focus-panel bar-warn stack-12"
        data-testid="handover-state-returning"
        aria-label="交还差异核对中"
      >
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <h3 className="subsection-title">本人代码接手（交还核对中 · RETURNING）</h3>
            <span className="badge badge-warn">正在核对本地变更差异</span>
          </div>
          {handover.fence_token != null ? (
            <span className="code-chip">fence-{handover.fence_token}</span>
          ) : null}
        </div>
        <div className="callout-strip" role="status">
          已提交本人停写交还，系统正在核对人工改动与基线差异并准备纳入完整自动测试与独立审查。核对完成前<strong>禁止继续修改工作区代码</strong>。
        </div>
        {handover.diff_summary ? (
          <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            最新差异摘要：{handover.diff_summary}
          </div>
        ) : null}
        <div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="handover-returning-refresh-btn"
            onClick={() => void onRefreshState()}
          >
            刷新交还核对状态
          </button>
        </div>
      </section>
    );
  }

  // 状态 3：接手中态
  if (effectiveStatus === 'IN_HANDOVER') {
    return (
      <InHandoverStatePanel
        task={task}
        handover={handover}
        baseDisabled={baseDisabled}
        conflictErrorBox={conflictErrorBox}
        onReturnHandover={async (body) => {
          setReturnFallbackToHandover(false);
          await onReturnHandover(body);
        }}
      />
    );
  }

  // 状态 4：交还差异核对与冲突处理态
  if (effectiveStatus === 'RETURN_CONFLICT') {
    return (
      <ReturnConflictStatePanel
        task={task}
        handover={handover}
        baseDisabled={baseDisabled}
        writeBusy={writeBusy}
        conflictErrorBox={conflictErrorBox}
        onReturnHandover={onReturnHandover}
        onCancelConflictReturn={() => setReturnFallbackToHandover(true)}
      />
    );
  }

  // 状态 2：等待 Agent 全单停写态
  if (effectiveStatus === 'WAITING_AGENT_STOP') {
    const barriers = handover.stop_barriers ?? [];
    return (
      <section
        className="focus-panel bar-warn stack-12"
        data-testid="handover-state-waiting-stop"
        aria-label="等待 Agent 全单停写"
      >
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <h3 className="subsection-title">本人代码接手（态 2/4 · 等待 Agent 全单停写）</h3>
            <span className="badge badge-warn">停写栅栏锁止中</span>
          </div>
          {handover.fence_token != null ? (
            <span className="code-chip">fence-{handover.fence_token}</span>
          ) : null}
        </div>

        <div
          className="callout-strip"
          role="alert"
          style={{
            background: 'var(--warn-soft)',
            color: 'var(--warn)',
            border: '1px solid var(--warn-border)',
            fontWeight: 600,
          }}
        >
          已撤销执行令牌，正在等待节点停写回执，收到停写回执前请勿修改代码。当前保持只读等待锁，不开放工作区指引与交还入口。
        </div>

        {barriers.length > 0 ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>仓库</th>
                  <th>执行流</th>
                  <th>停写确认状态</th>
                  <th>回执时间</th>
                </tr>
              </thead>
              <tbody>
                {barriers.map((item) => (
                  <tr key={`${item.repo_key}-${item.stream_id}`}>
                    <td className="mono">
                      <strong>{item.repo_key}</strong>
                    </td>
                    <td className="mono">{item.stream_id}</td>
                    <td>
                      <span className={item.stopped ? 'st-ok' : 'st-warn'}>
                        {item.stopped ? '✓ 已停写确认' : '等待停写回执...'}
                      </span>
                    </td>
                    <td className="mono">{item.acked_at ?? '等待中'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        <div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="handover-wait-refresh-btn"
            onClick={() => void onRefreshState()}
          >
            核对最新停写回执
          </button>
        </div>
      </section>
    );
  }

  // 状态 1：请求接手态
  const missingWrite =
    !handover.can_write_repos || (handover.missing_write_repos?.length ?? 0) > 0;
  const toggleRepo = (repoKey: string) => {
    setSelectedRepos((prev) =>
      prev.includes(repoKey) ? prev.filter((r) => r !== repoKey) : [...prev, repoKey],
    );
  };

  const handleRequest = async () => {
    const targetRepos = selectedRepos.length > 0 ? selectedRepos : defaultRepos;
    if (targetRepos.length === 0) {
      setLocalError('请至少选择 1 个接手仓库。');
      return;
    }
    if (!requestReason.trim()) {
      setLocalError('请填写本人接手原因。');
      return;
    }
    setLocalError(null);
    await onRequestHandover({
      expected_state_version: task.state_version,
      repo_keys: targetRepos,
      reason: requestReason.trim(),
    });
  };

  return (
    <section
      className={`focus-panel ${fixExhausted ? 'bar-danger' : 'bar-accent'} stack-12`}
      data-testid="handover-state-available"
      aria-label="本人代码接手请求"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h3 className="subsection-title">本人代码接手（态 1/4 · 请求接手）</h3>
          {fixExhausted ? (
            <span className="badge badge-danger">
              自动修复 {fixRoundsUsed}/{fixRoundsLimit} 已耗尽
            </span>
          ) : (
            <span className="badge badge-neutral">可由本人接手改码</span>
          )}
        </div>
        <span className={missingWrite ? 'st-danger' : 'st-ok'}>
          {missingWrite ? '✕ 缺少写权限' : '✓ 具备仓库写权'}
        </span>
      </div>

      <div className="callout-strip">
        发起接手后，平台将撤销当前执行令牌并通知 Agent <strong>全单停写</strong>；未收到节点停写回执前严禁修改代码。人工改码不扣减自动修复次数，交还后将一并纳入完整自动测试与独立审查。
      </div>

      {missingWrite ? (
        <div
          className="callout-strip"
          data-testid="handover-missing-write-notice"
          style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
        >
          缺少仓库写权限（
          <span className="mono">{(handover.missing_write_repos ?? []).join(', ') || '目标仓'}</span>
          ），当前禁止发起本人代码接手。
        </div>
      ) : null}

      {defaultRepos.length > 0 ? (
        <div className="stack-8">
          <div className="field-label">接手仓库范围</div>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
            {defaultRepos.map((repoKey) => (
              <label key={repoKey} className="switch-label">
                <input
                  type="checkbox"
                  disabled={baseDisabled || missingWrite}
                  checked={selectedRepos.includes(repoKey)}
                  onChange={() => toggleRepo(repoKey)}
                />
                <span className="mono">{repoKey}</span>
              </label>
            ))}
          </div>
        </div>
      ) : null}

      <div className="stack-8">
        <label htmlFor="handover-request-reason" className="field-label">
          接手原因（必填）
        </label>
        <input
          id="handover-request-reason"
          className="input"
          data-testid="handover-reason-input"
          disabled={baseDisabled || missingWrite}
          value={requestReason}
          onChange={(e) => setRequestReason(e.target.value)}
          placeholder={
            fixExhausted
              ? '例如：自动修复 3/3 耗尽，由本人修复 A3 边界条件'
              : '例如：由本人手工调整复杂状态机逻辑'
          }
        />
        {localError ? <div className="field-error">{localError}</div> : null}
      </div>

      {conflictErrorBox}

      <div>
        <button
          type="button"
          className={`btn ${fixExhausted ? 'btn-primary' : 'btn-secondary'} btn-sm`}
          data-testid="handover-request-btn"
          disabled={baseDisabled || missingWrite}
          title={missingWrite ? '缺少目标仓库写权限，无法发起接手' : undefined}
          onClick={() => void handleRequest()}
        >
          {fixExhausted ? '本人接手修复（自动修复已耗尽）' : '发起本人代码接手（触发 Agent 全单停写）'}
        </button>
      </div>
    </section>
  );
}
