import type { ACStatus, AcceptanceCriterion, ArtifactItem, TaskRunDetail } from '../api/types';
import type { TaskTestReportsResponse } from '../api/wave2Types';
import { TestRoundsSection } from './TestRoundsSection';

export interface ACMatrixProps {
  revisionNo: number;
  criteria: AcceptanceCriterion[];
  fixRoundsUsed: number;
  fixRoundsLimit: number;
  runs?: TaskRunDetail[];
  artifacts?: ArtifactItem[];
  testReports?: TaskTestReportsResponse | null;
  showEvidenceCards?: boolean;
}

const QUARANTINED_SAFE_PLACEHOLDER = '原始材料已隔离，普通入口不可查看或下载。';

/**
 * 固定四种验收条件状态：通过 / 未通过 / 证据不足 / 未执行（遵循 DESIGN.md §5.2）
 */
export function formatACStatus(status?: ACStatus): { label: string; className: string } {
  const normalized = (status ?? 'NOT_RUN').toUpperCase();
  if (normalized === 'PASS' || status === '通过') {
    return { label: '✓ 通过', className: 'st-ok' };
  }
  if (normalized === 'FAIL' || normalized === 'FAILED' || status === '未通过') {
    return { label: '× 未通过', className: 'st-danger' };
  }
  if (normalized === 'INSUFFICIENT_EVIDENCE' || status === '证据不足') {
    return { label: '证据不足', className: 'st-warn' };
  }
  return { label: '未执行', className: 'st-muted' };
}

function formatRunStatus(status: string): { label: string; className: string } {
  switch (status.toUpperCase()) {
    case 'FAILED':
      return { label: '失败（已安全结束）', className: 'st-danger' };
    case 'RUNNING':
      return { label: '当前活动执行', className: 'st-accent' };
    case 'COMPLETED':
      return { label: '已完成', className: 'st-ok' };
    case 'CANCELLED':
      return { label: '已取消', className: 'st-muted' };
    default:
      return { label: status, className: 'st-muted' };
  }
}

export function ACMatrix({
  revisionNo,
  criteria,
  fixRoundsUsed,
  fixRoundsLimit,
  runs = [],
  artifacts = [],
  testReports = null,
  showEvidenceCards = true,
}: ACMatrixProps) {
  const effectiveUsed = testReports ? testReports.fix_rounds_used : fixRoundsUsed;
  const effectiveLimit = testReports ? testReports.fix_rounds_limit : fixRoundsLimit;
  const remaining = Math.max(0, effectiveLimit - effectiveUsed);

  return (
    <div className="stack-24" data-testid="ac-matrix">
      {testReports ? <TestRoundsSection testReports={testReports} /> : null}

      <section className="flat-section stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">
            验收条件与复测对照（<span className="mono">v{revisionNo}</span>）
          </h2>
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            自动修复 {effectiveUsed}/{effectiveLimit} · 剩余 {remaining} 轮
          </span>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>编号</th>
                <th>用户可验证结果</th>
                <th>验证依据与复测记录</th>
                <th>当前状态</th>
              </tr>
            </thead>
            <tbody>
              {criteria.map((ac) => {
                const st = formatACStatus(ac.status);
                return (
                  <tr key={ac.id}>
                    <td className="mono">
                      <strong>{ac.id}</strong>
                    </td>
                    <td>
                      <strong>{ac.title}</strong>
                    </td>
                    <td>{ac.evidence ?? ac.expected ?? ac.method ?? '待执行验证'}</td>
                    <td>
                      <span className={st.className}>{st.label}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {runs.length > 0 ? (
        <section className="flat-section stack-12" data-testid="run-history-section">
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <h3 className="subsection-title">
              历史执行轮次（共 <span className="mono">{runs.length}</span> 轮）
            </h3>
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              失败与重做历史完整保留，同任务最多 1 个活动执行
            </span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>执行编号</th>
                  <th>轮次</th>
                  <th>受控节点</th>
                  <th>防串写代数</th>
                  <th>状态</th>
                  <th>执行说明与首败复测</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => {
                  const st = formatRunStatus(run.status);
                  return (
                    <tr key={run.id}>
                      <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                        <strong>{run.id}</strong>
                      </td>
                      <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                        #{run.run_no}
                      </td>
                      <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                        {run.node_id}
                      </td>
                      <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                        fence-{run.attempt_fence_token}
                      </td>
                      <td>
                        <span className={st.className}>{st.label}</span>
                      </td>
                      <td>{run.summary}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {showEvidenceCards && artifacts.length > 0 ? (
        <section className="flat-section stack-12" data-testid="artifacts-section">
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <h3 className="subsection-title">证据与脱敏核验材料</h3>
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              存疑原件物理隔离，普通入口绝不渲染敏感正文
            </span>
          </div>
          <div className="evidence-grid">
            {artifacts.map((art) => {
              const isQuarantined =
                art.sanitization_status === 'QUARANTINED' || !art.visible_in_normal_view;

              if (isQuarantined) {
                return (
                  <article
                    key={art.id}
                    className="evidence-box quarantined"
                    data-testid={`artifact-quarantined-${art.id}`}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: 8,
                        flexWrap: 'wrap',
                      }}
                    >
                      <strong style={{ fontSize: 13 }}>{art.title}</strong>
                      <span className="badge badge-danger">已隔离 · 禁止展示原件</span>
                    </div>
                    <div style={{ fontSize: 13, color: 'var(--danger)', fontWeight: 500 }}>
                      {QUARANTINED_SAFE_PLACEHOLDER}
                    </div>
                    {art.evidence_missing_reason ? (
                      <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                        合规说明：{art.evidence_missing_reason}
                      </div>
                    ) : null}
                    <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      {art.id} · {art.run_id} · 受限占位
                    </div>
                  </article>
                );
              }

              return (
                <article
                  key={art.id}
                  className="evidence-box"
                  data-testid={`artifact-clean-${art.id}`}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: 8,
                      flexWrap: 'wrap',
                    }}
                  >
                    <strong style={{ fontSize: 13 }}>{art.title}</strong>
                    <span className="st-ok" style={{ fontSize: 12 }}>
                      ✓ 脱敏复查通过
                    </span>
                  </div>
                  <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                    {art.summary ?? '已通过脱敏复查'}
                  </div>
                  <div
                    className="mono"
                    style={{
                      fontSize: 12,
                      color: 'var(--text-muted)',
                      display: 'flex',
                      justifyContent: 'space-between',
                      gap: 8,
                      flexWrap: 'wrap',
                    }}
                  >
                    <span>{art.run_id}</span>
                    {art.tested_commits_hash ? <span>提交 {art.tested_commits_hash}</span> : null}
                  </div>
                </article>
              );
            })}
          </div>
        </section>
      ) : null}
    </div>
  );
}
