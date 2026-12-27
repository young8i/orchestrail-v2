import type { PlanVersionDetail } from '../api/writeTypes';

export interface PlanRepoBaselineTableProps {
  plan: PlanVersionDetail;
}

export function PlanRepoBaselineTable({ plan }: PlanRepoBaselineTableProps) {
  const repoRows = Object.entries(plan.repo_baselines ?? {});
  const confirmedRepos = Array.isArray(plan.confirmed_repos) ? plan.confirmed_repos : [];
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>仓库</th>
            <th>本次用途</th>
            <th>冻结基线 SHA</th>
            <th>方案状态</th>
          </tr>
        </thead>
        <tbody>
          {repoRows.map(([repoKey, baselineSha]) => {
            const isConfirmedModify = confirmedRepos.includes(repoKey);
            return (
              <tr key={repoKey} style={!isConfirmedModify ? { opacity: 0.72 } : undefined}>
                <td className="mono">
                  <strong>{repoKey}</strong>
                </td>
                <td>
                  <span className={`badge ${isConfirmedModify ? 'badge-accent' : 'badge-neutral'}`}>
                    {isConfirmedModify ? '拟修改（纳入绑定）' : '仅联调（只读不可写）'}
                  </span>
                </td>
                <td className="mono">{baselineSha}</td>
                <td className="mono">{plan.status}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
