import type { DeliveryRepoItem } from '../api/types';

export interface DeliveryLedgerProps {
  repositories: DeliveryRepoItem[];
  title?: string;
  subtitle?: string;
  showTaskColumn?: boolean;
  onOpenTask?: (taskId: string) => void;
}

function formatActionRole(actionKind: string): { label: string; className: string } {
  switch (actionKind) {
    case 'CREATE_MR':
      return { label: '拟修改 · 创建 MR', className: 'st-accent' };
    case 'UPDATE_MR':
      return { label: '拟修改 · 更新 MR', className: 'st-accent' };
    case 'PLANNED_NOOP':
      return { label: '无需改动 · 仅联调', className: 'st-muted' };
    default:
      return { label: actionKind, className: 'st-muted' };
  }
}

function formatRepoStatus(repo: DeliveryRepoItem): { label: string; className: string } {
  if (repo.action_kind === 'PLANNED_NOOP' || repo.repo_status === 'NOOP') {
    return { label: '无变更规划（只读联调）', className: 'st-muted' };
  }
  if (repo.mode === 'SIMULATION' || repo.repo_status === 'SIMULATED') {
    return { label: '模拟交付 · 零写入', className: 'st-sim' };
  }
  switch (repo.repo_status) {
    case 'MR_VERIFIED':
      return { label: '✓ MR 已核实', className: 'st-ok' };
    case 'PUSHED':
      return { label: '已推送 · 待核实 MR', className: 'st-accent' };
    case 'PENDING':
      return { label: '待确认创建 MR', className: 'st-accent' };
    case 'UNKNOWN':
      return { label: '结果未知 · 需先对账', className: 'st-warn' };
    case 'FAILED':
      return { label: '× 交付失败', className: 'st-danger' };
    default:
      return { label: repo.repo_status, className: 'st-muted' };
  }
}

function formatMergeState(repo: DeliveryRepoItem): { label: string; className: string } {
  if (repo.action_kind === 'PLANNED_NOOP' || repo.merge_state === 'NOOP') {
    return { label: '不适用（无改动）', className: 'st-muted' };
  }
  switch (repo.merge_state) {
    case 'MERGED':
      return { label: '✓ 已合并', className: 'st-ok' };
    case 'OPENED':
      return { label: '待合并（只读）', className: 'st-accent' };
    case 'NOT_DELIVERED':
      return { label: '未交付', className: 'st-muted' };
    case 'UNKNOWN':
      return { label: '状态未知 · 待核对', className: 'st-warn' };
    default:
      return { label: repo.merge_state, className: 'st-muted' };
  }
}

export function DeliveryLedger({
  repositories,
  title = '逐仓交付台账',
  subtitle = '无需改动仓库（PLANNED_NOOP）仅记录联调基线，不创建空 MR',
  showTaskColumn = false,
  onOpenTask,
}: DeliveryLedgerProps) {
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
          <table>
            <thead>
              <tr>
                {showTaskColumn ? <th>任务</th> : null}
                <th>仓库</th>
                <th>用途与动作</th>
                <th>受测提交</th>
                <th>目标分支</th>
                <th>MR / 交付状态</th>
                <th>只读合并状态</th>
                <th>变更说明</th>
              </tr>
            </thead>
            <tbody>
              {repositories.map((repo) => {
                const isNoop = repo.action_kind === 'PLANNED_NOOP';
                const role = formatActionRole(repo.action_kind);
                const repoStatus = formatRepoStatus(repo);
                const mergeState = formatMergeState(repo);
                const key = `${repo.task_id ?? 'cur'}-${repo.repo_key}-${repo.tested_commit}`;

                return (
                  <tr key={key} data-repo-key={repo.repo_key} data-action-kind={repo.action_kind}>
                    {showTaskColumn ? (
                      <td className="mono">
                        {repo.task_id && onOpenTask ? (
                          <button
                            type="button"
                            className="code-chip"
                            onClick={() => onOpenTask(repo.task_id!)}
                          >
                            {repo.task_id}
                          </button>
                        ) : (
                          <span className="code-chip">{repo.task_id ?? '—'}</span>
                        )}
                      </td>
                    ) : null}
                    <td className="mono">
                      <strong>{repo.repo_key}</strong>
                    </td>
                    <td>
                      <span className={role.className}>{role.label}</span>
                    </td>
                    <td className="mono">{repo.tested_commit}</td>
                    <td className="mono">{repo.target_branch}</td>
                    <td>
                      {isNoop ? (
                        <span className="st-muted" data-testid={`noop-state-${repo.repo_key}`}>
                          {repoStatus.label}
                        </span>
                      ) : (
                        <div className="stack-8" style={{ gap: 2 }}>
                          {repo.mr_ref ? (
                            repo.mr_url ? (
                              <a
                                href={repo.mr_url}
                                target="_blank"
                                rel="noreferrer noopener"
                                className="mono"
                              >
                                {repo.mr_ref} ↗
                              </a>
                            ) : (
                              <span className="mono">{repo.mr_ref}</span>
                            )
                          ) : null}
                          <span className={repoStatus.className}>{repoStatus.label}</span>
                        </div>
                      )}
                    </td>
                    <td>
                      <span className={mergeState.className}>{mergeState.label}</span>
                    </td>
                    <td>{repo.summary}</td>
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
