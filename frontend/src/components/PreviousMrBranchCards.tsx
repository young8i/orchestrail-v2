import type { DeliveryPreflightRepo } from '../api/wave2Types';

export interface PreviousMrBranchCardsProps {
  repositories: DeliveryPreflightRepo[];
  onRecheck?: () => void;
  recheckDisabled?: boolean;
}

export function hasPreviousMrBlocking(repositories: DeliveryPreflightRepo[]): boolean {
  return repositories.some(
    (repo) =>
      repo.re_delivery_branch === 'BLOCKED_EXTERNAL_COMMITS' ||
      repo.re_delivery_branch === 'BLOCKED_UNKNOWN_OR_CONFLICT' ||
      repo.blocking_code === 'PREVIOUS_MR_EXTERNAL_COMMITS' ||
      repo.blocking_code === 'PREVIOUS_MR_STATE_UNKNOWN',
  );
}

/**
 * 原 MR 四分支引导卡（含他人提交深红安全停顿卡，v2-3-ui-spec.md §3 & V2-012）：
 * 1. UPDATE_OPEN_MR：原 MR 开放且无他人改动，推送更新原 MR
 * 2. CREATE_AFTER_MERGED：原 MR 已合并，新分支另建关联 MR
 * 3. CREATE_AFTER_CLOSED：原 MR 已关闭未合并，新分支另建（不重开原 MR）
 * 4. BLOCKED_EXTERNAL_COMMITS：含他人提交深红停顿卡（硬禁写、严禁强推覆盖）
 * 5. BLOCKED_UNKNOWN_OR_CONFLICT：状态不可核实/多候选阻塞卡
 * 6. REUSE_UNCHANGED_MR：本轮无新增改动，沿用原 MR 依据
 */
export function PreviousMrBranchCards({
  repositories,
  onRecheck,
  recheckDisabled = false,
}: PreviousMrBranchCardsProps) {
  const branchRepos = repositories.filter(
    (r) =>
      r.re_delivery_branch &&
      r.re_delivery_branch !== 'INITIAL_CREATE' &&
      r.action_kind !== 'PLANNED_NOOP',
  );

  if (branchRepos.length === 0) return null;

  return (
    <section className="stack-12" data-testid="previous-mr-branch-cards" aria-label="再交付原 MR 四分支处置指引">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <h3 className="subsection-title">验收退回再交付 · 原 MR 四分支处置核验</h3>
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          逐仓核对远端原 MR 实时状态与源分支 Head，严禁强推覆盖他人提交
        </span>
      </div>

      {branchRepos.map((repo) => {
        const branch = repo.re_delivery_branch ?? '';
        const mrLink = repo.previous_mr_ref ? (
          repo.previous_mr_url ? (
            <a
              href={repo.previous_mr_url}
              target="_blank"
              rel="noreferrer noopener"
              className="mono"
            >
              {repo.previous_mr_ref} ↗
            </a>
          ) : (
            <span className="mono">{repo.previous_mr_ref}</span>
          )
        ) : (
          <span className="mono">原 MR</span>
        );

        if (branch === 'BLOCKED_EXTERNAL_COMMITS') {
          return (
            <article
              key={repo.repo_key}
              className="branch-card branch-danger stack-8"
              role="alert"
              data-testid={`branch-card-${repo.repo_key}`}
              data-branch-type="BLOCKED_EXTERNAL_COMMITS"
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <span className="badge badge-danger">✕ 检测到他人提交 · 已阻塞交付（严禁强推覆盖）</span>
                  <span className="code-chip">{repo.repo_key}</span>
                  {mrLink}
                </div>
                <span className="code-chip">PREVIOUS_MR_EXTERNAL_COMMITS</span>
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-primary)' }}>
                检测到原开放 MR {mrLink} 的源分支存在他人新提交
                {repo.external_commit_count ? `（新增 ${repo.external_commit_count} 个提交）` : ''}
                ；为防止覆盖他人代码，系统已硬性禁用整单真实交付确认与自动推送。
              </div>
              <div className="kv-list">
                <div className="kv-k">期望源分支 Head</div>
                <div className="kv-v mono" data-testid={`expected-head-${repo.repo_key}`}>
                  {repo.expected_source_head_sha ?? '—'}
                </div>
                <div className="kv-k">远端当前 Head</div>
                <div className="kv-v mono st-danger" data-testid={`remote-head-${repo.repo_key}`}>
                  {repo.remote_source_head_sha ?? '—'}
                </div>
                {repo.external_commit_authors && repo.external_commit_authors.length > 0 ? (
                  <>
                    <div className="kv-k">远端新增提交作者</div>
                    <div className="kv-v">{repo.external_commit_authors.join('、')}</div>
                  </>
                ) : null}
              </div>
              <div className="callout-strip stack-8" style={{ background: 'var(--bg-canvas)' }}>
                <div style={{ fontWeight: 600, fontSize: 12, color: 'var(--text-primary)' }}>
                  合规人工处理与核验步骤（绝不强推覆盖）：
                </div>
                <ol style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: 'var(--text-secondary)' }}>
                  <li>打开远端 MR 核对他人提交内容与冲突影响；</li>
                  <li>方式 A：人工同步合入他人提交后，回到本任务重新触发完整复测与独立审查；</li>
                  <li>方式 B：确认与原分支解耦后，改用全新源分支另建关联 MR 并重新预检确认。</li>
                </ol>
                {repo.previous_mr_url ? (
                  <div>
                    <a
                      href={repo.previous_mr_url}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="btn btn-secondary btn-sm"
                    >
                      查看远端 MR 差异 ↗
                    </a>
                  </div>
                ) : null}
              </div>
            </article>
          );
        }

        if (branch === 'BLOCKED_UNKNOWN_OR_CONFLICT') {
          return (
            <article
              key={repo.repo_key}
              className="branch-card branch-danger stack-8"
              role="alert"
              data-testid={`branch-card-${repo.repo_key}`}
              data-branch-type="BLOCKED_UNKNOWN_OR_CONFLICT"
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <span className="badge badge-danger">✕ 原 MR 状态不可核实或存在多候选 · 已阻塞</span>
                  <span className="code-chip">{repo.repo_key}</span>
                </div>
                <span className="code-chip">PREVIOUS_MR_STATE_UNKNOWN</span>
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                无法唯一核实原 MR {mrLink} 的远端状态
                {repo.candidate_mrs && repo.candidate_mrs.length > 0
                  ? `（候选：${repo.candidate_mrs.join('、')}）`
                  : ''}
                ，已禁用真实交付确认。
              </div>
              {onRecheck ? (
                <div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={recheckDisabled}
                    onClick={onRecheck}
                  >
                    重新只读核查
                  </button>
                </div>
              ) : null}
            </article>
          );
        }

        if (branch === 'CREATE_AFTER_CLOSED') {
          return (
            <article
              key={repo.repo_key}
              className="branch-card branch-warn stack-8"
              data-testid={`branch-card-${repo.repo_key}`}
              data-branch-type="CREATE_AFTER_CLOSED"
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span className="badge badge-warn">原 MR 已关闭 · 新分支另建（不重开原 MR）</span>
                <span className="code-chip">{repo.repo_key}</span>
                <span className="mono" style={{ fontSize: 12 }}>旧 MR {mrLink}（已关闭未合并）</span>
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                已核对缺失变更，本次将使用新源分支 <span className="mono">{repo.source_branch ?? '新分支'}</span> 另建关联 MR，
                <strong>绝不自动重开</strong>已关闭的 {mrLink}，并保留旧关闭记录。
              </div>
            </article>
          );
        }

        if (branch === 'CREATE_AFTER_MERGED') {
          return (
            <article
              key={repo.repo_key}
              className="branch-card branch-accent stack-8"
              data-testid={`branch-card-${repo.repo_key}`}
              data-branch-type="CREATE_AFTER_MERGED"
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span className="badge badge-accent">原 MR 已合并 · 另建关联 MR</span>
                <span className="code-chip">{repo.repo_key}</span>
                <span className="mono" style={{ fontSize: 12 }}>关联原 MR {mrLink}（已合并）</span>
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                原 MR {mrLink} 已合入目标分支 <span className="mono">{repo.target_branch}</span>，
                本次基于修复基线 <span className="mono">{repo.frozen_target_head}</span> 使用新分支{' '}
                <span className="mono">{repo.source_branch ?? '新分支'}</span> 另建关联 MR。
              </div>
            </article>
          );
        }

        if (branch === 'REUSE_UNCHANGED_MR') {
          return (
            <article
              key={repo.repo_key}
              className="branch-card branch-ok stack-8"
              data-testid={`branch-card-${repo.repo_key}`}
              data-branch-type="REUSE_UNCHANGED_MR"
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span className="badge badge-ok">✓ 沿用原 MR · 无新增改动不重复推送</span>
                <span className="code-chip">{repo.repo_key}</span>
                {mrLink}
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                本轮该仓无新增代码改动且原 MR {mrLink} 满足当前基线要求，直接沿用原 MR 依据进入整体验收。
              </div>
            </article>
          );
        }

        return (
          <article
            key={repo.repo_key}
            className="branch-card branch-accent stack-8"
            data-testid={`branch-card-${repo.repo_key}`}
            data-branch-type="UPDATE_OPEN_MR"
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className="badge badge-accent">更新原 MR · 沿用并推送更新</span>
              <span className="code-chip">{repo.repo_key}</span>
              <span className="mono" style={{ fontSize: 12 }}>原 MR {mrLink}（开放）</span>
            </div>
            <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
              目标分支 <span className="mono">{repo.target_branch}</span> 未变，已核验远端源分支 Head（
              <span className="mono">{repo.remote_source_head_sha ?? repo.expected_source_head_sha ?? repo.tested_commit}</span>
              ）无他人提交，本次直接推送新受测提交 <span className="mono">{repo.tested_commit}</span> 并更新原 MR {mrLink}。
            </div>
          </article>
        );
      })}
    </section>
  );
}
