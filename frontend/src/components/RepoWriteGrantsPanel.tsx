import { useEffect, useMemo, useState } from 'react';
import type { ApiError } from '../api/errors';
import type { ProjectReadinessResponse, TaskDetailCore } from '../api/types';
import type {
  ExecutionView,
  HandoverState,
  RepoWriteGrantsRequest,
  TaskOperationRequest,
} from '../api/wave2Types';

export interface RepoWriteGrantsPanelProps {
  task: TaskDetailCore;
  execution: ExecutionView | null;
  handover: HandoverState | null;
  projectReadiness?: ProjectReadinessResponse | null;
  deliveryMode?: 'SIMULATION' | 'REAL' | string | null;
  confirmedReposFallback?: string[];
  isTerminal: boolean;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onGrantWriteAccess: (body: RepoWriteGrantsRequest) => Promise<void>;
  onRetryOperation: (body: TaskOperationRequest) => Promise<void>;
}

/**
 * 083b131 契约项 1：逐仓写授权（POST /v2/tasks/{id}/repo-write-grants）与缺权重试（RETRY）：
 * - 确认方案不自动授予写权，须另行按当前版本逐仓授权；联调仓永远不授权；
 * - 按 /execution 的 confirmed_repos 与 writable_repos 计算缺失写权仓库；
 * - 命中 422 WRITE_GRANT_MISSING 或存在缺权仓时提供逐仓补权表单与 RETRY 重试入口。
 */
const EMPTY_REPOS: string[] = [];

export function RepoWriteGrantsPanel({
  task,
  execution,
  handover,
  projectReadiness = null,
  deliveryMode = null,
  confirmedReposFallback = EMPTY_REPOS,
  isTerminal,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onGrantWriteAccess,
  onRetryOperation,
}: RepoWriteGrantsPanelProps) {
  const confirmedRepos = useMemo(() => {
    const base =
      execution && Array.isArray(execution.confirmed_repos) && execution.confirmed_repos.length > 0
        ? execution.confirmed_repos
        : confirmedReposFallback;
    return Array.from(new Set(base));
  }, [confirmedReposFallback, execution]);

  const writableSet = useMemo(
    () => new Set(Array.isArray(execution?.writable_repos) ? execution.writable_repos : []),
    [execution],
  );

  const missingRepos = useMemo(() => {
    const fromExec = confirmedRepos.filter((r) => !writableSet.has(r));
    const fromHandover = Array.isArray(handover?.missing_write_repos)
      ? handover.missing_write_repos
      : [];
    return Array.from(new Set([...fromExec, ...fromHandover]));
  }, [confirmedRepos, handover?.missing_write_repos, writableSet]);

  const [selectedRepos, setSelectedRepos] = useState<string[]>(missingRepos);
  const [reason, setReason] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  const repoSyncKey = `${missingRepos.join(',')}|${confirmedRepos.join(',')}`;
  useEffect(() => {
    setSelectedRepos(missingRepos.length > 0 ? missingRepos : confirmedRepos);
  }, [repoSyncKey]); // eslint-disable-line react-hooks/exhaustive-deps

  if (confirmedRepos.length === 0 && missingRepos.length === 0) return null;

  const isSingleRepo = confirmedRepos.length === 1;
  const singleRepoKey = isSingleRepo ? confirmedRepos[0]! : null;
  const singleRepoMeta = singleRepoKey
    ? projectReadiness?.repositories.find((r) => r.repo_key === singleRepoKey) ?? null
    : null;
  const effectiveDeliveryMode = (deliveryMode ?? projectReadiness?.default_delivery_mode ?? 'SIMULATION').toUpperCase();
  const isWriteGrantErr = writeError?.code === 'WRITE_GRANT_MISSING';
  const canRetry =
    !isTerminal &&
    (missingRepos.length > 0 ||
      isWriteGrantErr ||
      Boolean(execution?.available_actions?.includes('RETRY')));
  const disabled =
    isTerminal || connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;

  const toggleRepo = (repoKey: string) => {
    setSelectedRepos((prev) =>
      prev.includes(repoKey) ? prev.filter((item) => item !== repoKey) : [...prev, repoKey],
    );
  };

  const handleGrantSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetRepos = isSingleRepo && singleRepoKey ? [singleRepoKey] : selectedRepos;
    if (targetRepos.length === 0) {
      setLocalError('请至少选择 1 个已确认拟修改仓库进行逐仓写授权。');
      return;
    }
    if (!reason.trim()) {
      setLocalError('请填写本版本逐仓写授权原因。');
      return;
    }
    setLocalError(null);
    await onGrantWriteAccess({
      expected_state_version: execution?.state_version ?? task.state_version,
      repo_keys: targetRepos,
      reason: reason.trim(),
    });
    setReason('');
  };

  const handleRetry = async () => {
    setLocalError(null);
    await onRetryOperation({
      expected_state_version: execution?.state_version ?? task.state_version,
      action: 'RETRY',
      reason: '逐仓写权限已补齐，复核并重试受控执行',
    });
  };

  return (
    <section
      className={`focus-panel ${missingRepos.length > 0 || isWriteGrantErr ? 'bar-warn' : 'bar-ok'} stack-12`}
      data-testid="repo-write-grants-panel"
      aria-label="逐仓写授权与缺权重试"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h3 className="subsection-title">本版本逐仓写授权与缺权重试</h3>
          {missingRepos.length > 0 || isWriteGrantErr ? (
            <span className="badge badge-warn" data-testid="write-grant-missing-badge">
              缺写权：{missingRepos.join(', ') || '待补齐'}
            </span>
          ) : (
            <span className="badge badge-ok" data-testid="write-grant-ready-badge">
              ✓ 全部确认仓已授写权
            </span>
          )}
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          POST /v2/tasks/{task.id}/repo-write-grants
        </span>
      </div>

      <div className="callout-strip">
        规则说明：确认方案仅锁定范围，<strong>不自动授予写权限</strong>；须另行按当前版本显式授权（仅联调仓永远不授权；<span className="mono">recheck_permission</span> 仅复核权限，不会授予写权）。
      </div>

      {isSingleRepo && singleRepoKey ? (
        <div
          className="repo-single-grant-card stack-8"
          data-testid="single-repo-write-grant-card"
          data-grant-repo={singleRepoKey}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className="badge badge-neutral">单仓强确认</span>
              <span className="mono">
                目标仓库：<strong>{singleRepoKey}</strong>
              </span>
              {singleRepoMeta?.target_branch ? (
                <span className="code-chip mono">目标分支：{singleRepoMeta.target_branch}</span>
              ) : null}
              <span className={`badge ${effectiveDeliveryMode === 'REAL' ? 'badge-accent' : 'badge-sim'}`}>
                {effectiveDeliveryMode === 'REAL' ? 'REAL 真实受控交付' : 'SIMULATION 模拟交付'}
              </span>
            </div>
            <span className={writableSet.has(singleRepoKey) ? 'st-ok' : 'st-danger'}>
              {writableSet.has(singleRepoKey) ? '✓ 已授写权' : '✕ 缺少本版本写授权'}
            </span>
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            {singleRepoMeta?.project_path ? (
              <span className="mono" style={{ marginRight: 8 }}>
                {singleRepoMeta.project_path}
              </span>
            ) : null}
            仅授权隔离 Worktree 写权，远端推送仍须通过构建/自测、独立审查与本人交付确认。
          </div>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>确认拟修改仓库</th>
                <th>当前版本写授权态</th>
                <th>选择补权</th>
              </tr>
            </thead>
            <tbody>
              {confirmedRepos.map((repoKey) => {
                const granted = writableSet.has(repoKey);
                return (
                  <tr key={repoKey} data-grant-repo={repoKey}>
                    <td className="mono">
                      <strong>{repoKey}</strong>
                    </td>
                    <td>
                      <span className={granted ? 'st-ok' : 'st-danger'}>
                        {granted ? '✓ 已授写权' : '✕ 缺少本版本写授权'}
                      </span>
                    </td>
                    <td>
                      <label className="switch-label">
                        <input
                          type="checkbox"
                          data-testid={`grant-repo-checkbox-${repoKey}`}
                          disabled={disabled}
                          checked={selectedRepos.includes(repoKey)}
                          onChange={() => toggleRepo(repoKey)}
                        />
                        <span>授权写入</span>
                      </label>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {isWriteGrantErr ? (
        <div
          className="callout-strip"
          role="alert"
          data-testid="write-grant-422-banner"
          style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
        >
          <span className="code-chip" style={{ marginRight: 6 }}>
            WRITE_GRANT_MISSING
          </span>
          {writeError.userMessage}
          {writeError.details?.missing_items?.length
            ? `（缺项：${writeError.details.missing_items.join('、')}）`
            : ''}
        </div>
      ) : null}

      {!isTerminal ? (
        <form className="stack-12" onSubmit={(e) => void handleGrantSubmit(e)}>
          <div className="stack-8">
            <label htmlFor="repo-write-grant-reason" className="field-label">
              本版本逐仓写授权原因（必填）
            </label>
            <input
              id="repo-write-grant-reason"
              className="input"
              data-testid="repo-grant-reason-input"
              disabled={disabled}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="例如：核对方案与基线无误，授予当前版本隔离沙箱写权"
            />
            {localError ? <div className="field-error">{localError}</div> : null}
          </div>

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              data-testid="submit-repo-write-grants-btn"
              disabled={disabled || (!isSingleRepo && selectedRepos.length === 0)}
            >
              {writeBusy
                ? '正在授予写权...'
                : isSingleRepo && singleRepoKey
                  ? `确认授予 ${singleRepoKey} 本版本隔离写权`
                  : '授予所选仓库本版本写权'}
            </button>
            {canRetry ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                data-testid="retry-after-grant-btn"
                disabled={disabled}
                onClick={() => void handleRetry()}
              >
                复核写权并重试执行（RETRY）
              </button>
            ) : null}
          </div>
        </form>
      ) : null}
    </section>
  );
}
