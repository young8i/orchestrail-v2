import type { ReadOnlyApiClient } from '../api/client';
import type { BrowserProfilePolicy, BrowserRunnerMode } from '../api/executionNodeTypes';
import type { ACStatus, AcceptanceCriterion, ArtifactItem, TaskRunDetail } from '../api/types';
import type { TaskTestReportsResponse } from '../api/wave2Types';
import { TestRoundsSection } from './TestRoundsSection';

export interface ACMatrixProps {
  taskId?: string;
  revisionNo: number;
  criteria: AcceptanceCriterion[];
  fixRoundsUsed: number;
  fixRoundsLimit: number;
  runs?: TaskRunDetail[];
  artifacts?: ArtifactItem[];
  testReports?: TaskTestReportsResponse | null;
  apiClient?: ReadOnlyApiClient;
  browserRunnerMode?: BrowserRunnerMode | string | null;
  browserProfilePolicy?: BrowserProfilePolicy | string | null;
  showEvidenceCards?: boolean;
}

const QUARANTINED_SAFE_PLACEHOLDER = '原始材料已隔离，普通入口不可查看或下载。';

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
  taskId,
  revisionNo,
  criteria,
  fixRoundsUsed,
  fixRoundsLimit,
  runs = [],
  artifacts = [],
  testReports = null,
  apiClient,
  browserRunnerMode,
  browserProfilePolicy,
  showEvidenceCards = true,
}: ACMatrixProps) {
  const effectiveUsed = testReports ? testReports.fix_rounds_used : fixRoundsUsed;
  const effectiveLimit = testReports ? testReports.fix_rounds_limit : fixRoundsLimit;
  const remaining = Math.max(0, effectiveLimit - effectiveUsed);

  return (
    <div className="stack-16" data-testid="ac-matrix">
      {testReports ? (
        <TestRoundsSection
          taskId={taskId}
          testReports={testReports}
          apiClient={apiClient}
          browserRunnerMode={browserRunnerMode}
          browserProfilePolicy={browserProfilePolicy}
        />
      ) : null}

      <section className="flat-section stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">
            验收条件与复测核验（<span className="mono">v{revisionNo}</span>）
          </h2>
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            自动修复 {effectiveUsed}/{effectiveLimit} · 剩余 {remaining} 轮
          </span>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th style={{ width: 52 }}>编号</th>
                <th>验收条件与验证依据</th>
                <th style={{ width: 92, textAlign: 'right' }}>当前状态</th>
              </tr>
            </thead>
            <tbody>
              {criteria.map((ac) => {
                const st = formatACStatus(ac.status);
                return (
                  <tr key={ac.id}>
                    <td className="mono" style={{ color: 'var(--text-muted)' }}>
                      {ac.id}
                    </td>
                    <td>
                      <div style={{ fontWeight: 500 }}>{ac.title}</div>
                      <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
                        {ac.evidence ?? ac.expected ?? ac.method ?? '待执行验证'}
                      </div>
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      <span className={st.className}>{st.label}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {runs.length > 0 ? (
          <div className="stack-12" style={{ paddingTop: 12, borderTop: '1px solid var(--border-hairline)' }} data-testid="run-history-section">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap', gap: 8 }}>
              <h3 className="subsection-title">
                执行轮次记录（共 <span className="mono">{runs.length}</span> 轮）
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
                    <th>节点与代数</th>
                    <th>状态</th>
                    <th>执行说明与复测结果</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => {
                    const st = formatRunStatus(run.status);
                    return (
                      <tr key={run.id}>
                        <td className="mono" style={{ whiteSpace: 'nowrap', fontWeight: 500 }}>
                          {run.id} <span style={{ color: 'var(--text-muted)' }}>#{run.run_no}</span>
                        </td>
                        <td className="mono" style={{ whiteSpace: 'nowrap', color: 'var(--text-muted)' }}>
                          {run.node_id} · fence-{run.attempt_fence_token}
                        </td>
                        <td>
                          <span className={st.className}>{st.label}</span>
                        </td>
                        <td style={{ color: 'var(--text-secondary)' }}>{run.summary}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}

        {showEvidenceCards && artifacts.length > 0 ? (
          <div
            className="stack-12"
            style={{ paddingTop: 12, borderTop: '1px solid var(--border-hairline)' }}
            data-testid="artifacts-section"
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap', gap: 8 }}>
              <h3 className="subsection-title">证据与脱敏核验材料</h3>
              <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                存疑原件已隔离，普通入口不展示敏感内容
              </span>
            </div>
            <div className="evidence-list">
              {artifacts.map((art) => {
                const isQuarantined =
                  art.sanitization_status === 'QUARANTINED' || !art.visible_in_normal_view;

                if (isQuarantined) {
                  return (
                    <article
                      key={art.id}
                      className="evidence-item quarantined"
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
                        <span style={{ fontSize: 13, fontWeight: 500 }}>{art.title}</span>
                        <span className="badge badge-danger">已隔离 · 禁止展示原件</span>
                      </div>
                      <div style={{ fontSize: 13, color: 'var(--danger)', fontWeight: 500 }}>
                        {QUARANTINED_SAFE_PLACEHOLDER}
                      </div>
                      {art.evidence_missing_reason ? (
                        <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                          说明：{art.evidence_missing_reason}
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
                    className="evidence-item"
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
                      <span style={{ fontSize: 13, fontWeight: 500 }}>{art.title}</span>
                      <span className="st-ok" style={{ fontSize: 12 }}>
                        ✓ 脱敏复查通过
                      </span>
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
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
          </div>
        ) : null}
      </section>
    </div>
  );
}
