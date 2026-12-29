import { useState } from 'react';
import type { TaskDetailCore } from '../api/types';
import type {
  ExecutionControlState,
  TaskOperationAction,
  TaskOperationRequest,
} from '../api/wave2Types';

export interface ExecutionControlPanelProps {
  task: TaskDetailCore;
  control: ExecutionControlState;
  executionStage?: string | null;
  executionPhase?: string | null;
  availableActions?: string[];
  fixRoundsUsed: number;
  fixRoundsLimit: number;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  onSubmitOperation: (body: TaskOperationRequest) => Promise<void>;
  onRefreshState: () => Promise<void>;
}

/**
 * F-18 / F-19 执行控制与状态面板：
 * - 暂停 / 恢复动作与恢复前置校验清单；
 * - 取消中（CANCELLING）：纯进度展示态，严禁渲染 V2-056 重做草稿输入框或保存草稿按钮；
 * - 节点失联待运维核实留据（STOP_VERIFICATION_PENDING）：冻结写操作，等待运维提交独立停机证据；
 * - 安全结束后提供重做（不重置修复次数）或已取消/失败结案（无未决外部操作）。
 */
export function ExecutionControlPanel({
  task,
  control,
  executionStage,
  executionPhase,
  availableActions = [],
  fixRoundsUsed,
  fixRoundsLimit,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  onSubmitOperation,
  onRefreshState,
}: ExecutionControlPanelProps) {
  const [reason, setReason] = useState('');
  const [redoNotes, setRedoNotes] = useState('');
  const [confirmRedoFromPaused, setConfirmRedoFromPaused] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const runStatus = control.run_status.toUpperCase();
  const isTerminal =
    Boolean(control.terminal_closure) ||
    runStatus === 'COMPLETED' ||
    (executionStage ?? '').toUpperCase() === 'TERMINAL';
  const disabled =
    isTerminal || connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;

  const submitOp = async (
    action: TaskOperationAction,
    opts?: { requireReason?: boolean; notes?: string },
  ) => {
    if (opts?.requireReason && !reason.trim()) {
      setLocalError('请填写操作原因后再提交。');
      return;
    }
    setLocalError(null);
    await onSubmitOperation({
      expected_state_version: task.state_version,
      action,
      reason: reason.trim() || undefined,
      ...(opts?.notes ? { redo_notes: opts.notes } : {}),
    });
    setReason('');
    setRedoNotes('');
    setConfirmRedoFromPaused(false);
  };

  // 0. 任务已进入终态（COMPLETED / terminal_closure）：禁用并隐藏全部执行控制写按钮
  if (isTerminal) {
    return (
      <section
        className="focus-panel bar-ok stack-12"
        data-testid="exec-state-terminal"
        aria-label="任务已进入终态"
      >
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">执行已结束（终态 · 全部执行控制已禁用）</h3>
          <span className="badge badge-neutral">
            {control.terminal_closure?.kind ?? runStatus}
          </span>
        </div>
        <div className="callout-strip" data-testid="terminal-closure-banner">
          {control.terminal_closure
            ? `终态结案（${control.terminal_closure.kind} · 不计入成功交付）：${control.terminal_closure.reason}`
            : '当前任务已处于终态，不再允许暂停、恢复、取消或重做操作。'}
        </div>
      </section>
    );
  }

  // 1. 节点失联待运维核实安全停止留据
  if (runStatus === 'STOP_VERIFICATION_PENDING') {
    const info = control.node_lost_info;
    return (
      <section
        className="focus-panel bar-danger stack-12"
        data-testid="exec-state-node-lost"
        aria-label="执行节点失联待运维核实留据"
      >
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <h3 className="subsection-title">执行节点失联 · 停止状态待运维核实留据</h3>
            <span className="badge badge-danger">写操作已冻结 · 继续占用活动名额</span>
          </div>
          {info?.node_id ? <span className="code-chip">{info.node_id}</span> : null}
        </div>

        <div
          className="callout-strip"
          role="alert"
          style={{
            background: 'var(--danger-soft)',
            color: 'var(--danger)',
            border: '1px solid var(--danger-border)',
          }}
        >
          <strong>超时或节点离线不能代替安全结束证明。</strong>当前已冻结全部写操作并锁定活动 Run 名额，须由获授权运维人员在管理中心提交独立停机证据与无外部写入留据后方可释放名额；运维核实后绝不会自动启动重做，仍由本人手动决定重做或结案。
        </div>

        {info ? (
          <div className="kv-list">
            <div className="kv-k">失联节点</div>
            <div className="kv-v mono">{info.node_id}</div>
            <div className="kv-k">关联执行</div>
            <div className="kv-v mono">{info.run_id}</div>
            <div className="kv-k">最后心跳</div>
            <div className="kv-v mono">{info.last_heartbeat}</div>
            <div className="kv-k">异常原因</div>
            <div className="kv-v">{info.reason}</div>
          </div>
        ) : null}

        <div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="node-lost-refresh-btn"
            onClick={() => void onRefreshState()}
          >
            刷新运维留据状态
          </button>
        </div>
      </section>
    );
  }

  // 2. 取消中状态：纯进度展示态（严格禁止 V2-056 任何重做草稿输入）
  if (runStatus === 'CANCELLING') {
    const stages = control.cancel_stages ?? [
      { key: 'revoke-token', label: '撤销防串写令牌与执行写权', status: 'DONE' },
      { key: 'stop-sandbox', label: '终止受控沙箱与隔离测试服务', status: 'IN_PROGRESS' },
      { key: 'check-external', label: '核查未决外部写入操作', status: 'PENDING' },
    ];
    return (
      <section
        className="focus-panel bar-warn stack-12"
        data-testid="exec-state-cancelling"
        aria-label="执行取消中进度"
      >
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <h3 className="subsection-title">正在取消本次执行（纯进度展示态）</h3>
            <span className="badge badge-warn">清理与安全终止中</span>
          </div>
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            未决外部操作：{control.pending_external_ops ? '核查中' : '无'}
          </span>
        </div>

        <div className="callout-strip">
          正在等待节点确认安全终止并释放活动 Run 名额。全部阶段完成后将开放「重做（新建 Run）」或「以已取消结案」入口。
        </div>

        <ul className="structured-missing-list" data-testid="cancel-progress-list">
          {stages.map((st) => (
            <li key={st.key} className="missing-item-row">
              <span
                className={
                  st.status === 'DONE'
                    ? 'st-ok'
                    : st.status === 'IN_PROGRESS'
                      ? 'st-warn'
                      : 'st-muted'
                }
              >
                {st.status === 'DONE' ? '✓ 已完成' : st.status === 'IN_PROGRESS' ? '进行中' : '等待中'}
              </span>
              <strong>{st.label}</strong>
              {st.detail ? (
                <span style={{ color: 'var(--text-secondary)', fontSize: 12 }}>{st.detail}</span>
              ) : null}
            </li>
          ))}
        </ul>

        <div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="cancelling-refresh-btn"
            onClick={() => void onRefreshState()}
          >
            刷新取消进度
          </button>
        </div>
      </section>
    );
  }

  // 3. 已安全结束（CANCELLED / FAILED）：展示重做或非成功结案
  if (runStatus === 'CANCELLED' || runStatus === 'FAILED') {
    const blockedByExternal = Boolean(control.pending_external_ops);
    return (
      <section
        className="focus-panel bar-warn stack-12"
        data-testid="exec-state-stopped"
        aria-label="安全结束后的收尾与重做控制"
      >
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">
            当前执行已安全结束（{runStatus === 'CANCELLED' ? '已取消' : '失败'}）
          </h3>
          <span className="code-chip">
            自动修复已用 {fixRoundsUsed}/{fixRoundsLimit}（重做不重置）
          </span>
        </div>

        {control.terminal_closure ? (
          <div className="callout-strip" data-testid="terminal-closure-banner">
            <strong>非成功结案台账（{control.terminal_closure.kind} · 不计入成功交付）</strong>：
            {control.terminal_closure.reason}
          </div>
        ) : (
          <>
            <div className="callout-strip">
              活动执行名额已释放且核实无未决外部操作。您可以填写调整建议发起重做（新建 Run，保留既有修复计数），或确认非成功结案。
            </div>
            <div className="form-row-2">
              <div className="stack-8">
                <label htmlFor="exec-redo-notes" className="field-label">
                  重做调整建议（重做时选填）
                </label>
                <input
                  id="exec-redo-notes"
                  className="input"
                  data-testid="exec-redo-notes-input"
                  disabled={disabled}
                  value={redoNotes}
                  onChange={(e) => setRedoNotes(e.target.value)}
                  placeholder="说明下一轮 Run 需要重点调整的方向"
                />
              </div>
              <div className="stack-8">
                <label htmlFor="exec-close-reason" className="field-label">
                  非成功结案原因（结案时必填）
                </label>
                <input
                  id="exec-close-reason"
                  className="input"
                  data-testid="exec-close-reason-input"
                  disabled={disabled}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="例如：需求变更取消或外部依赖长期阻塞"
                />
              </div>
            </div>
            {localError ? <div className="field-error">{localError}</div> : null}
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button type="button" className="btn btn-primary btn-sm" data-testid="exec-redo-btn" disabled={disabled || blockedByExternal} onClick={() => void submitOp('REDO', { notes: redoNotes.trim() || undefined })}>新建 Run 重做（保留修复计数 {fixRoundsUsed}/{fixRoundsLimit}）</button>
              <button type="button" className="btn btn-secondary btn-sm" data-testid="exec-close-cancelled-btn" disabled={disabled || blockedByExternal} onClick={() => void submitOp('CLOSE_CANCELLED', { requireReason: true })}>以已取消结案</button>
              <button type="button" className="btn btn-danger-outline btn-sm" data-testid="exec-close-failed-btn" disabled={disabled || blockedByExternal} onClick={() => void submitOp('CLOSE_FAILED', { requireReason: true })}>以失败结案</button>
            </div>
          </>
        )}
      </section>
    );
  }

  // 4. 运行中（RUNNING）或已暂停（PAUSED）控制区
  const isPaused = runStatus === 'PAUSED';
  const prechecks = isPaused
    ? (control.resume_prechecks ?? [])
    : (control.pause_prechecks ?? []);
  const hasFailedPrecheck = prechecks.some((item) => !item.passed);

  return (
    <section
      className={`focus-panel ${isPaused ? 'bar-warn' : 'bar-accent'} stack-12`}
      data-testid="exec-control-panel"
      aria-label="执行控制区"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h3 className="subsection-title">
            执行控制（{isPaused ? '已暂停 · 仍占活动名额' : '受控运行中'}）
          </h3>
          <span className={`badge ${isPaused ? 'badge-warn' : 'badge-accent'}`}>
            {isPaused ? 'PAUSED' : runStatus}
          </span>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          自动修复 {fixRoundsUsed}/{fixRoundsLimit}
        </span>
      </div>

      {prechecks.length > 0 ? (
        <div className="stack-8" data-testid="exec-precheck-list">
          <div className="field-label">
            {isPaused ? '恢复原执行前置校验清单' : '暂停前置校验清单'}
          </div>
          <ul className="check-list">
            {prechecks.map((chk) => (
              <li key={chk.key} className="check-row">
                <span>
                  {chk.label}
                  {chk.detail ? `（${chk.detail}）` : ''}
                </span>
                <span className={chk.passed ? 'st-ok' : 'st-danger'}>
                  {chk.passed ? '✓ 通过' : '✕ 阻塞'}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="stack-8">
        <label htmlFor="exec-op-reason" className="field-label">
          暂停 / 取消操作原因（取消时必填）
        </label>
        <input
          id="exec-op-reason"
          className="input"
          data-testid="exec-op-reason-input"
          disabled={disabled}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="记录暂停或取消本次执行的原因"
        />
        {localError ? <div className="field-error">{localError}</div> : null}
      </div>

      {(executionStage ?? '').toUpperCase() === 'REPLAN_REQUIRED' ? (
        <div className="callout-strip" data-testid="replan-required-notice" style={{ background: 'var(--warn-soft)', color: 'var(--warn)' }}>
          当前阶段为 <span className="mono">REPLAN_REQUIRED</span>，须先取消并安全结束当前执行后再发起重做。
        </div>
      ) : null}

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {isPaused ? (
          <>
            <button type="button" className="btn btn-primary btn-sm" data-testid="exec-resume-btn" disabled={disabled || hasFailedPrecheck} onClick={() => void submitOp('RESUME')}>恢复原执行</button>
            <button type="button" className="btn btn-secondary btn-sm" data-testid="exec-paused-redo-toggle-btn" disabled={disabled} onClick={() => setConfirmRedoFromPaused((v) => !v)}>安全结束并改走重做</button>
          </>
        ) : (
          <button type="button" className="btn btn-secondary btn-sm" data-testid="exec-pause-btn" disabled={disabled || hasFailedPrecheck} onClick={() => void submitOp('PAUSE')}>暂停执行（保留活动名额）</button>
        )}
        {availableActions.includes('RETRY') &&
        (executionPhase ?? '').toUpperCase() !== 'AI_BUDGET_HARD_LIMIT_BLOCKED' ? (
          <button type="button" className="btn btn-primary btn-sm" data-testid="exec-retry-btn" disabled={disabled} onClick={() => void submitOp('RETRY')}>复核并原地重试（RETRY · 不扣修复次数）</button>
        ) : null}
        <button type="button" className="btn btn-danger-outline btn-sm" data-testid="exec-cancel-btn" disabled={disabled} onClick={() => void submitOp('CANCEL', { requireReason: true })}>取消本次执行</button>
      </div>

      {confirmRedoFromPaused ? (
        <div className="callout-strip stack-8" data-testid="paused-redo-warning" style={{ background: 'var(--warn-soft)', color: 'var(--warn)', border: '1px solid var(--warn-border)' }}>
          <div>警告：重做须先安全结束当前执行，结束后不能原地恢复，且已用修复次数（<span className="mono">{fixRoundsUsed}/{fixRoundsLimit}</span>）不会重置。</div>
          <div>
            <button type="button" className="btn btn-danger-outline btn-sm" data-testid="confirm-paused-cancel-for-redo-btn" disabled={disabled} onClick={() => void submitOp('CANCEL', { requireReason: true })}>确认先安全结束当前执行</button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
