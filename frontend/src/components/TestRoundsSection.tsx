import { lazy, Suspense, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import {
  browserRunnerMeta,
  type BrowserProfilePolicy,
  type BrowserRunnerMode,
} from '../api/executionNodeTypes';
import type { CommandStepResult } from '../api/genericRepoTypes';
import type {
  SanitizedScreenshotRef,
  TaskTestReportsResponse,
  TestOutcomeCategory,
} from '../api/wave2Types';
import { BrowserRunnerStatusStrip } from './BrowserRunnerStatusStrip';
import { CommandStepsStrip } from './CommandStepsStrip';
import { TestPreviewLeaseCard } from './TestPreviewLeaseCard';
import { ViewSkeleton } from './ViewSkeleton';

const LazyEvidenceScreenshotDrawer = lazy(() =>
  import('./EvidenceScreenshotDrawer').then((m) => ({ default: m.EvidenceScreenshotDrawer })),
);
const LazyCommandLogDrawer = lazy(() =>
  import('./CommandLogDrawer').then((m) => ({ default: m.CommandLogDrawer })),
);

export interface TestRoundsSectionProps {
  taskId?: string;
  testReports: TaskTestReportsResponse;
  apiClient?: ReadOnlyApiClient;
  browserRunnerMode?: BrowserRunnerMode | string | null;
  browserProfilePolicy?: BrowserProfilePolicy | string | null;
}

interface ActiveScreenshotModal {
  roundNo: number;
  acId: string;
  testedCommitsSummary: string;
  screenshots: SanitizedScreenshotRef[];
}

export function formatOutcomeCategory(category: TestOutcomeCategory): {
  label: string;
  badgeClass: string;
} {
  switch (category) {
    case 'PASS':
      return { label: '✓ 通过', badgeClass: 'badge-ok' };
    case 'FUNCTIONAL_FAILURE':
      return { label: '功能失败', badgeClass: 'badge-danger' };
    case 'ENV_INTERRUPTED':
      return { label: '环境中断重试 · 不扣次数', badgeClass: 'badge-warn' };
    case 'EVIDENCE_INCOMPLETE':
      return { label: '证据不全补采 · 不扣次数', badgeClass: 'badge-warn' };
    default:
      return { label: category, badgeClass: 'badge-neutral' };
  }
}

export function TestRoundsSection({
  taskId,
  testReports,
  apiClient,
  browserRunnerMode,
  browserProfilePolicy,
}: TestRoundsSectionProps) {
  const [screenshotModal, setScreenshotModal] = useState<ActiveScreenshotModal | null>(null);
  const [activeCommandLog, setActiveCommandLog] = useState<{
    roundNo: number;
    step: CommandStepResult;
  } | null>(null);
  const { fix_rounds_used, fix_rounds_limit, preview_lease, rounds } = testReports;
  const remaining = Math.max(0, fix_rounds_limit - fix_rounds_used);
  const exhausted = fix_rounds_limit > 0 && fix_rounds_used >= fix_rounds_limit;
  const latestRound = rounds[rounds.length - 1] ?? null;
  const maxEnvRetry = rounds.reduce((acc, r) => Math.max(acc, r.env_retry_count), 0);
  const envRetryLimit = latestRound?.env_retry_limit ?? 1;
  const testedCommitsText = latestRound
    ? Object.entries(latestRound.tested_commits_map)
        .map(([repo, sha]) => `${repo}@${sha}`)
        .join(' · ')
    : '待开测';

  const effectiveRunnerMode = latestRound?.browser_run?.runner_mode ?? browserRunnerMode ?? null;
  const effectiveRunnerVersion = latestRound?.browser_run?.runner_version ?? null;
  const effectiveProfilePolicy =
    latestRound?.browser_run?.profile_policy ?? browserProfilePolicy ?? null;

  return (
    <div className="stack-16" data-testid="test-rounds-section">
      {effectiveRunnerMode ? (
        <BrowserRunnerStatusStrip
          runnerMode={effectiveRunnerMode}
          runnerVersion={effectiveRunnerVersion}
          profilePolicy={effectiveProfilePolicy}
          compact
        />
      ) : null}

      <div className="metrics-strip" data-testid="test-metrics-strip">
        <div className="metrics-cell">
          <span className="metrics-label">受测提交组合</span>
          <span className="mono metrics-value">{testedCommitsText}</span>
        </div>
        <div className="metrics-cell">
          <span className="metrics-label">测试轮次</span>
          <span className="mono metrics-value">第 {rounds.length} 轮</span>
        </div>
        <div className="metrics-cell">
          <span className="metrics-label">自动修复计数</span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span
              className={`mono metrics-value ${exhausted ? 'st-danger' : ''}`}
              data-testid="fix-rounds-counter"
            >
              {fix_rounds_used}/{fix_rounds_limit}（剩余 {remaining} 轮）
            </span>
            <span className="fix-pills" aria-hidden="true">
              {Array.from({ length: fix_rounds_limit }).map((_, idx) => (
                <span
                  key={idx}
                  className={`fix-pill ${
                    idx < fix_rounds_used ? (exhausted ? 'exhausted' : 'used') : ''
                  }`}
                />
              ))}
            </span>
          </div>
        </div>
        <div className="metrics-cell">
          <span className="metrics-label">环境自动重试</span>
          <span className="mono metrics-value">
            {maxEnvRetry}/{envRetryLimit}
          </span>
        </div>
      </div>

      <div className="callout-strip" data-testid="fix-count-rule-note">
        计次规则：仅 <strong>功能失败</strong> 触发 Agent 首次实际改码时扣减 <span className="mono">1</span> 次（同轮多仓仅扣 <span className="mono">1</span> 次）；<strong>环境重试 / 补采证据 / 人工改码不扣减自动修复次数</strong>（含节点离线、Temporal 派发异常与 Ego Lite 接管），重做不重置计数。
      </div>

      {preview_lease ? <TestPreviewLeaseCard lease={preview_lease} /> : null}

      {rounds.length > 0 ? (
        <section className="flat-section stack-12" data-testid="test-rounds-history">
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <h3 className="subsection-title">多轮测修与三类故障分流台账</h3>
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              区分功能失败、环境中断重试与证据不全补采
            </span>
          </div>
          <div className="stack-12">
            {rounds.map((round) => {
              const cat = formatOutcomeCategory(round.outcome_category);
              const roundCommitsText =
                Object.entries(round.tested_commits_map)
                  .map(([repo, sha]) => `${repo}@${sha}`)
                  .join(' · ') || '—';
              const roundRunner = round.browser_run
                ? browserRunnerMeta(round.browser_run.runner_mode, round.browser_run.runner_version)
                : null;
              return (
                <article
                  key={`${round.run_id}-r${round.round_no}`}
                  className="diff-card stack-8"
                  data-testid={`test-round-${round.round_no}`}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 8,
                      flexWrap: 'wrap',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <span className="code-chip">第 {round.round_no} 轮</span>
                      <span className="code-chip">{round.run_id}</span>
                      <span className={`badge ${cat.badgeClass}`} data-testid={`round-category-${round.round_no}`}>
                        {cat.label}
                      </span>
                      {round.counts_against_fix_limit ? (
                        <span className="badge badge-danger">扣减自动修复 1 次</span>
                      ) : (
                        <span className="badge badge-neutral">不扣减自动修复次数</span>
                      )}
                      {round.executed_node_id ? (
                        <span className="code-chip mono" data-testid={`round-node-chip-${round.round_no}`}>
                          节点: {round.executed_node_id}
                        </span>
                      ) : null}
                      {roundRunner ? (
                        <span
                          className={`badge ${roundRunner.badgeClass} mono`}
                          data-testid={`round-browser-chip-${round.round_no}`}
                        >
                          引擎: {roundRunner.shortLabel}
                        </span>
                      ) : null}
                      {round.browser_run?.user_takeover_detected ? (
                        <span className="badge badge-neutral" data-testid={`round-takeover-chip-${round.round_no}`}>
                          含本人接管协同（不扣次）
                        </span>
                      ) : null}
                      {round.manual_code_edit ? (
                        <span className="badge badge-accent">含人工改码（不扣次）</span>
                      ) : null}
                      {round.preview_mode === 'HEADLESS_CHECKS_ONLY' ? (
                        <span className="badge badge-neutral">无可视化预览模式</span>
                      ) : null}
                    </div>
                    <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      环境重试 {round.env_retry_count}/{round.env_retry_limit ?? 1}
                    </span>
                  </div>

                  {round.summary ? (
                    <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{round.summary}</div>
                  ) : null}

                  {round.command_steps && round.command_steps.length > 0 ? (
                    <CommandStepsStrip
                      roundNo={round.round_no}
                      steps={round.command_steps}
                      canViewLog={Boolean(taskId && apiClient)}
                      onOpenLog={(step) => setActiveCommandLog({ roundNo: round.round_no, step })}
                    />
                  ) : null}

                  {round.ac_results.length > 0 ? (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>AC</th>
                            <th>分流结论</th>
                            <th>预期 vs 实际</th>
                            <th>脱敏截图 / 隔离状态</th>
                          </tr>
                        </thead>
                        <tbody>
                          {round.ac_results.map((item, idx) => {
                            const itemCat = item.outcome_category
                              ? formatOutcomeCategory(item.outcome_category)
                              : null;
                            const cleanShots = item.sanitized_screenshots ?? [];
                            return (
                              <tr key={`${round.round_no}-${item.ac_id}-${idx}`}>
                                <td className="mono">
                                  <strong>{item.ac_id}</strong>
                                </td>
                                <td>
                                  {itemCat ? (
                                    <span className={`badge ${itemCat.badgeClass}`}>
                                      {itemCat.label}
                                    </span>
                                  ) : (
                                    <span className="mono">{item.status}</span>
                                  )}
                                </td>
                                <td>
                                  <div>预期：{item.expected}</div>
                                  <div style={{ color: 'var(--text-secondary)' }}>
                                    实际：{item.actual}
                                  </div>
                                  {item.failure_reason ? (
                                    <div style={{ color: 'var(--danger)', fontSize: 12 }}>
                                      原因：{item.failure_reason}
                                    </div>
                                  ) : null}
                                </td>
                                <td>
                                  {(item.quarantined_count ?? 0) > 0 ? (
                                    <div className="stack-6">
                                      <span
                                        className="badge badge-danger"
                                        data-testid={`quarantined-ac-badge-${round.round_no}-${item.ac_id}`}
                                      >
                                        {item.quarantined_count} 份原件已隔离（普通入口不展示正文）
                                      </span>
                                      <span className="st-muted" style={{ fontSize: 12 }}>
                                        原件查看入口已禁用 · 仅限独立安全员受限复查
                                      </span>
                                    </div>
                                  ) : cleanShots.length > 0 ? (
                                    apiClient ? (
                                      <button
                                        type="button"
                                        className="btn btn-secondary btn-sm"
                                        data-testid={`open-evidence-screenshots-btn-${round.round_no}-${item.ac_id}`}
                                        onClick={() =>
                                          setScreenshotModal({
                                            roundNo: round.round_no,
                                            acId: item.ac_id,
                                            testedCommitsSummary: roundCommitsText,
                                            screenshots: cleanShots,
                                          })
                                        }
                                      >
                                        查看 {cleanShots.length} 份脱敏截图
                                      </button>
                                    ) : (
                                      <span className="st-ok">
                                        ✓ {cleanShots.length} 份已脱敏核验
                                      </span>
                                    )
                                  ) : (
                                    <span className="st-muted">—</span>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                </article>
              );
            })}
          </div>
        </section>
      ) : null}

      {screenshotModal && apiClient ? (
        <Suspense fallback={<ViewSkeleton variant="modal" label="正在按需加载脱敏截图查看器..." />}>
          <LazyEvidenceScreenshotDrawer
            open={Boolean(screenshotModal)}
            roundNo={screenshotModal.roundNo}
            acId={screenshotModal.acId}
            testedCommitsSummary={screenshotModal.testedCommitsSummary}
            screenshots={screenshotModal.screenshots}
            apiClient={apiClient}
            onClose={() => setScreenshotModal(null)}
          />
        </Suspense>
      ) : null}

      {activeCommandLog && taskId && apiClient ? (
        <Suspense fallback={<ViewSkeleton variant="modal" label="正在按需加载脱敏命令日志抽屉..." />}>
          <LazyCommandLogDrawer
            open={Boolean(activeCommandLog)}
            taskId={taskId}
            roundNo={activeCommandLog.roundNo}
            step={activeCommandLog.step}
            apiClient={apiClient}
            onClose={() => setActiveCommandLog(null)}
          />
        </Suspense>
      ) : null}
    </div>
  );
}
