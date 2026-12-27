import type { DeliveryRepoItem } from '../api/types';

export interface DeliveryLedgerProps {
  repositories: DeliveryRepoItem[];
  title?: string;
  subtitle?: string;
  showTaskColumn?: boolean;
  actionDisabled?: boolean;
  onOpenTask?: (taskId: string) => void;
  onReconcileRepo?: (repo: DeliveryRepoItem) => Promise<void> | void;
  onRefreshMergeStatus?: (repo: DeliveryRepoItem) => Promise<void> | void;
}

function formatActionRole(actionKind: string): { label: string; className: string } {
  switch (actionKind) {
    case 'CREATE_MR':
      return { label: '待建 MR', className: 'plan-pill plan-pill-active' };
    case 'UPDATE_MR':
      return { label: '更新 MR', className: 'plan-pill plan-pill-active' };
    case 'PLANNED_NOOP':
      return { label: '仅联调 · 不建 MR', className: 'st-muted' };
    default:
      return { label: actionKind, className: 'st-muted' };
  }
}

function formatRepoStatus(
  repo: DeliveryRepoItem,
): { label: string; className: string; isBadge?: boolean; ariaLabel: string } {
  if (
    repo.action_kind === 'PLANNED_NOOP' ||
    repo.repo_status === 'NOOP' ||
    repo.repo_status === 'PLANNED_NOOP'
  ) {
    return {
      label: '无变更规划（只读联调）',
      className: 'st-muted',
      ariaLabel: '无需改动，无 MR',
    };
  }
  if (repo.mode === 'SIMULATION' || repo.repo_status === 'SIMULATED') {
    return {
      label: 'SIMULATED · 零写入',
      className: 'badge badge-sim',
      isBadge: true,
      ariaLabel: '模拟交付，零远端写入',
    };
  }
  switch (repo.repo_status) {
    case 'MR_VERIFIED':
      return { label: '✓ 已核实', className: 'st-ok', ariaLabel: 'MR 已核实' };
    case 'REUSED_MR':
      return { label: '✓ 沿用原 MR', className: 'st-ok', ariaLabel: '沿用原 MR' };
    case 'IN_FLIGHT':
      return { label: '◌ 写入中…', className: 'badge badge-accent', isBadge: true, ariaLabel: '写入中' };
    case 'PUSHED':
      return { label: '↑ 已推送 · 建 MR 中', className: 'badge badge-accent', isBadge: true, ariaLabel: '已推送待建 MR' };
    case 'PENDING':
      return { label: '待写入', className: 'st-muted', ariaLabel: '待写入' };
    case 'WRITE_UNKNOWN':
    case 'UNKNOWN':
      return {
        label: '! 写入未知 · 已锁止',
        className: 'badge badge-warn',
        isBadge: true,
        ariaLabel: '写入结果未知，已锁止重复推送',
      };
    case 'CONFIRMED_NOT_APPLIED':
      return {
        label: '○ 确认未生效 · 可补交',
        className: 'badge badge-warn',
        isBadge: true,
        ariaLabel: '权威确认未生效，可补交',
      };
    case 'FAILED':
      return {
        label: '✕ 写入失败',
        className: 'badge badge-danger',
        isBadge: true,
        ariaLabel: '写入失败',
      };
    default:
      return { label: repo.repo_status, className: 'st-muted', ariaLabel: repo.repo_status };
  }
}

function formatMergeState(repo: DeliveryRepoItem): { label: string; className: string } {
  if (repo.action_kind === 'PLANNED_NOOP' || repo.merge_state === 'NOOP') {
    return { label: '无需改动', className: 'st-muted' };
  }
  if (repo.mode === 'SIMULATION') {
    return { label: '无真实 MR', className: 'st-muted' };
  }
  switch (repo.merge_state) {
    case 'MERGED':
      return { label: '✓ 已合并', className: 'st-ok' };
    case 'OPENED':
      return { label: '待合并（只读）', className: 'st-accent' };
    case 'CLOSED':
      return { label: '✕ 已关闭', className: 'st-danger' };
    case 'NOT_DELIVERED':
      return { label: '未交付', className: 'st-muted' };
    case 'UNKNOWN':
      return { label: '! 当前未知 · 待核对', className: 'st-warn' };
    default:
      return { label: repo.merge_state, className: 'st-muted' };
  }
}

function shortTime(iso?: string | null): string {
  if (!iso) return '';
  const match = iso.match(/(\d{2}:\d{2})/);
  return match ? match[1]! : iso;
}

export function DeliveryLedger({
  repositories,
  title = '逐仓交付台账',
  subtitle = '无需改动仓库仅作联调只读依赖，不创建空 MR',
  showTaskColumn = false,
  actionDisabled = false,
  onOpenTask,
  onReconcileRepo,
  onRefreshMergeStatus,
}: DeliveryLedgerProps) {
  const showActionsCol = Boolean(
    (onReconcileRepo || onRefreshMergeStatus) &&
      repositories.some(
        (repo) =>
          repo.repo_status === 'WRITE_UNKNOWN' ||
          repo.repo_status === 'UNKNOWN' ||
          (repo.mode !== 'SIMULATION' &&
            repo.action_kind !== 'PLANNED_NOOP' &&
            repo.owner_can_access_mr !== false &&
            (repo.repo_status === 'MR_VERIFIED' || repo.repo_status === 'REUSED_MR')),
      ),
  );

  return (
    <section className="flat-section stack-12" data-testid="delivery-ledger">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <h2 className="section-title">{title}</h2>
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>{subtitle}</span>
      </div>

      {repositories.length === 0 ? (
        <div className="empty-state">当前无可访问的逐仓交付记录。</div>
      ) : (
        <div className="table-wrap">
          <table className="responsive-table">
            <thead>
              <tr>
                {showTaskColumn ? <th>任务</th> : null}
                <th>仓库与变更说明</th>
                <th>受测提交</th>
                <th>规划</th>
                <th>MR / 交付状态</th>
                <th>合并进度</th>
                {showActionsCol ? <th>受控操作</th> : null}
              </tr>
            </thead>
            <tbody>
              {repositories.map((repo) => {
                const isNoop = repo.action_kind === 'PLANNED_NOOP';
                const isSim = repo.mode === 'SIMULATION';
                const isWriteUnknown =
                  repo.repo_status === 'WRITE_UNKNOWN' || repo.repo_status === 'UNKNOWN';
                const isVerified =
                  repo.repo_status === 'MR_VERIFIED' || repo.repo_status === 'REUSED_MR';
                const mrAccessMissing = repo.owner_can_access_mr === false;
                const role = formatActionRole(repo.action_kind);
                const repoStatus = formatRepoStatus(repo);
                const mergeState = formatMergeState(repo);
                const key = `${repo.task_id ?? 'cur'}-${repo.delivery_id ?? 'd'}-${repo.repo_key}-${repo.tested_commit}`;
                const observedLabel = shortTime(repo.observed_at ?? repo.last_verified_at);

                return (
                  <tr
                    key={key}
                    data-repo-key={repo.repo_key}
                    data-action-kind={repo.action_kind}
                    data-repo-status={repo.repo_status}
                  >
                    {showTaskColumn ? (
                      <td className="mono cell-task" data-label="任务">
                        {repo.task_id && onOpenTask ? (
                          <button
                            type="button"
                            className="code-chip code-chip-link"
                            onClick={() => onOpenTask(repo.task_id!)}
                          >
                            {repo.task_id} →
                          </button>
                        ) : (
                          <span className="code-chip">{repo.task_id ?? '—'}</span>
                        )}
                      </td>
                    ) : null}
                    <td className="cell-primary" data-label="仓库与变更说明">
                      <div
                        className="mono"
                        style={{
                          fontWeight: 500,
                          color: isNoop ? 'var(--text-muted)' : 'var(--text-primary)',
                        }}
                      >
                        {repo.repo_key}
                      </div>
                      <div
                        style={{
                          fontSize: 12,
                          color: isNoop ? 'var(--text-muted)' : 'var(--text-secondary)',
                          marginTop: 2,
                        }}
                      >
                        {repo.summary}
                      </div>
                    </td>
                    <td className="mono" style={{ whiteSpace: 'nowrap' }} data-label="受测提交">
                      <span className="code-chip">
                        {isNoop ? repo.tested_commit : `${repo.tested_commit} → ${repo.target_branch}`}
                      </span>
                    </td>
                    <td data-label="规划">
                      <span className={role.className}>{role.label}</span>
                    </td>
                    <td data-label="MR / 交付状态">
                      {isNoop ? (
                        <span className="st-muted" data-testid={`noop-state-${repo.repo_key}`}>
                          {repoStatus.label}
                        </span>
                      ) : mrAccessMissing ? (
                        <span
                          className="badge badge-danger"
                          data-testid={`mr-access-missing-${repo.repo_key}`}
                        >
                          ✕ 缺少访问权 · 阻塞验收
                        </span>
                      ) : (
                        <div className="stack-8" style={{ gap: 4 }}>
                          {!isSim && repo.mr_ref ? (
                            repo.mr_url ? (
                              <a
                                href={repo.mr_url}
                                target="_blank"
                                rel="noreferrer noopener"
                                className="mono"
                                data-testid={`mr-link-${repo.repo_key}`}
                              >
                                {repo.mr_ref} ↗
                              </a>
                            ) : (
                              <span className="mono">{repo.mr_ref}</span>
                            )
                          ) : isSim ? (
                            <span className="st-muted" style={{ fontSize: 12 }}>
                              无真实 MR
                            </span>
                          ) : null}
                          <span
                            className={repoStatus.className}
                            aria-label={repoStatus.ariaLabel}
                            data-testid={`repo-status-${repo.repo_key}`}
                          >
                            {repoStatus.label}
                          </span>
                          {repo.failure_reason ? (
                            <span style={{ fontSize: 12, color: 'var(--danger)' }}>
                              {repo.failure_reason}
                            </span>
                          ) : null}
                        </div>
                      )}
                    </td>
                    <td data-label="合并进度">
                      <div className="stack-8" style={{ gap: 2 }}>
                        <span
                          className={mergeState.className}
                          data-testid={`merge-state-${repo.repo_key}`}
                        >
                          {mergeState.label}
                        </span>
                        {observedLabel ? (
                          <span
                            className="mono"
                            style={{ fontSize: 12, color: 'var(--text-muted)' }}
                            data-testid={`observed-at-${repo.repo_key}`}
                          >
                            核实 {observedLabel}
                          </span>
                        ) : null}
                        {repo.refresh_succeeded === false ? (
                          <span
                            style={{ fontSize: 12, color: 'var(--warn)' }}
                            data-testid={`refresh-failed-${repo.repo_key}`}
                          >
                            本次刷新失败 · 当前状态未知
                          </span>
                        ) : null}
                      </div>
                    </td>
                    {showActionsCol ? (
                      <td data-label="受控操作">
                        {isWriteUnknown && onReconcileRepo ? (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            style={{ borderColor: 'var(--warn)', color: 'var(--warn)' }}
                            data-testid={`reconcile-repo-btn-${repo.repo_key}`}
                            disabled={actionDisabled}
                            onClick={() => void onReconcileRepo(repo)}
                          >
                            只读对账
                          </button>
                        ) : !isSim &&
                          !isNoop &&
                          !mrAccessMissing &&
                          isVerified &&
                          onRefreshMergeStatus ? (
                          <button
                            type="button"
                            className="btn btn-subtle btn-sm"
                            data-testid={`refresh-merge-btn-${repo.repo_key}`}
                            disabled={actionDisabled}
                            onClick={() => void onRefreshMergeStatus(repo)}
                          >
                            刷新合并状态
                          </button>
                        ) : (
                          <span className="st-muted" style={{ fontSize: 12 }}>
                            —
                          </span>
                        )}
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
