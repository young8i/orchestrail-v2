import type { BrowserProfilePolicy, BrowserRunnerMode } from '../api/executionNodeTypes';
import type { ProjectReadinessResponse, ProjectSummary } from '../api/types';
import { BrowserRunnerSelector } from './BrowserRunnerStatusStrip';
import { ProjectReposSummaryCard } from './ProjectReposSummaryCard';

export interface TaskBasicFieldsSectionProps {
  projectId: string;
  projects?: ProjectSummary[];
  projectReadiness?: ProjectReadinessResponse | null;
  taskType: string;
  title: string;
  goal: string;
  deliveryMode: 'SIMULATION' | 'REAL';
  browserRunner?: BrowserRunnerMode;
  browserProfilePolicy?: BrowserProfilePolicy;
  allowedBrowserRunners?: BrowserRunnerMode[];
  realDeliveryAllowed?: boolean;
  titleError?: string;
  goalError?: string;
  onChangeProject: (v: string) => void;
  onChangeTaskType: (v: string) => void;
  onChangeTitle: (v: string) => void;
  onChangeGoal: (v: string) => void;
  onChangeDeliveryMode: (v: 'SIMULATION' | 'REAL') => void;
  onChangeBrowserRunner?: (v: BrowserRunnerMode) => void;
  onChangeBrowserProfilePolicy?: (v: BrowserProfilePolicy) => void;
}

export function TaskBasicFieldsSection({
  projectId,
  projects = [],
  projectReadiness = null,
  taskType,
  title,
  goal,
  deliveryMode,
  browserRunner = 'playwright_chromium',
  browserProfilePolicy = 'ISOLATED_EPHEMERAL',
  allowedBrowserRunners,
  realDeliveryAllowed,
  titleError,
  goalError,
  onChangeProject,
  onChangeTaskType,
  onChangeTitle,
  onChangeGoal,
  onChangeDeliveryMode,
  onChangeBrowserRunner,
  onChangeBrowserProfilePolicy,
}: TaskBasicFieldsSectionProps) {
  const projectOptions: ProjectSummary[] =
    projects.length > 0
      ? projects
      : projectReadiness
        ? [
            {
              project_id: projectReadiness.project_id,
              name: projectReadiness.name,
              readiness_status: projectReadiness.readiness_status,
              repo_topology:
                projectReadiness.repo_topology ??
                (projectReadiness.repositories.length === 1 ? 'SINGLE_REPO' : 'MULTI_REPO'),
              repo_count: projectReadiness.repositories.length,
            },
          ]
        : [
            {
              project_id: projectId || 'default-project',
              name: projectId || '当前项目',
              readiness_status: 'READY',
            },
          ];

  const hasCurrentOption = projectOptions.some((p) => p.project_id === projectId);
  const allOptions = hasCurrentOption
    ? projectOptions
    : [
        ...projectOptions,
        { project_id: projectId, name: projectId, readiness_status: 'READY' },
      ];

  return (
    <section className="flat-section stack-12">
      <h2 className="section-title">1. 基本信息与目标边界</h2>
      <div className="form-row-2">
        <div className="stack-8">
          <label htmlFor="task-project" className="field-label">
            所属项目空间
          </label>
          <select
            id="task-project"
            className="input mono"
            data-testid="composer-project-select"
            value={projectId}
            onChange={(e) => onChangeProject(e.target.value)}
          >
            {allOptions.map((item) => {
              const topoText =
                item.repo_topology === 'SINGLE_REPO' || item.repo_count === 1
                  ? '单仓'
                  : item.repo_count && item.repo_count > 1
                    ? `${item.repo_count} 仓`
                    : '';
              return (
                <option key={item.project_id} value={item.project_id}>
                  {item.project_id}（{item.name}
                  {topoText ? ` · ${topoText}` : ''}）
                </option>
              );
            })}
          </select>
        </div>
        <div className="stack-8">
          <label htmlFor="task-type" className="field-label">
            任务类型
          </label>
          <select
            id="task-type"
            className="input"
            value={taskType}
            onChange={(e) => onChangeTaskType(e.target.value)}
          >
            <option value="FEATURE">需求功能（FEATURE）</option>
            <option value="BUGFIX">缺陷修复（BUGFIX）</option>
            <option value="OPTIMIZATION">重构与优化（OPTIMIZATION）</option>
          </select>
        </div>
      </div>

      {projectReadiness ? <ProjectReposSummaryCard readiness={projectReadiness} compact /> : null}

      <div className="stack-8">
        <label htmlFor="task-title" className="field-label">
          任务标题（必填）
        </label>
        <input
          id="task-title"
          className={`input ${titleError ? 'input-error' : ''}`}
          aria-invalid={Boolean(titleError)}
          data-testid="composer-title-input"
          value={title}
          onChange={(e) => onChangeTitle(e.target.value)}
          placeholder="例如：病历列表支持按完整编号精确查询"
        />
        {titleError ? (
          <div className="field-error" data-testid="field-error-title">
            {titleError}
          </div>
        ) : null}
      </div>

      <div className="stack-8">
        <label htmlFor="task-goal" className="field-label">
          目标与边界说明（进入规划必填）
        </label>
        <textarea
          id="task-goal"
          className={`input ${goalError ? 'input-error' : ''}`}
          aria-invalid={Boolean(goalError)}
          rows={3}
          data-testid="composer-goal-input"
          value={goal}
          onChange={(e) => onChangeGoal(e.target.value)}
          placeholder="说明需要解决的问题、涉及用户操作与明确不做范围"
        />
        {goalError ? (
          <div className="field-error" data-testid="field-error-goal">
            {goalError}
          </div>
        ) : null}
      </div>

      <div className="stack-8">
        <span className="field-label">交付模式</span>
        <div className="filter-chips" role="radiogroup" aria-label="交付模式选择">
          <button
            type="button"
            role="radio"
            aria-checked={deliveryMode === 'SIMULATION'}
            className={`chip-btn ${deliveryMode === 'SIMULATION' ? 'active-sim' : ''}`}
            data-testid="delivery-mode-sim-btn"
            onClick={() => onChangeDeliveryMode('SIMULATION')}
          >
            模拟交付（DryRun · 零远端写入）
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={deliveryMode === 'REAL'}
            className={`chip-btn ${deliveryMode === 'REAL' ? 'active' : ''}`}
            data-testid="delivery-mode-real-btn"
            onClick={() => onChangeDeliveryMode('REAL')}
          >
            真实受控交付（REAL · 建 MR 不自动合并）
          </button>
        </div>

        {deliveryMode === 'REAL' ? (
          <div
            className="callout-strip"
            data-testid="composer-real-delivery-notice"
            style={
              realDeliveryAllowed === false
                ? { background: 'var(--danger-soft)', color: 'var(--danger)', border: '1px solid var(--danger-border)' }
                : { background: 'var(--accent-soft)', color: 'var(--accent)' }
            }
          >
            {realDeliveryAllowed === false
              ? '当前项目尚未开启 real_delivery_allowed：提交真实交付将在交付阶段返回 422 REAL_DELIVERY_NOT_ENABLED 阻塞，绝不静默降级为模拟完成。'
              : '将推送分支至内部 GitLab 靶标仓并创建/更新 MR，平台绝不自动合并或发布（V2-019）。'}
          </div>
        ) : null}
      </div>

      {onChangeBrowserRunner && onChangeBrowserProfilePolicy ? (
        <BrowserRunnerSelector
          value={browserRunner}
          profilePolicy={browserProfilePolicy}
          allowedRunners={allowedBrowserRunners}
          onChangeRunner={onChangeBrowserRunner}
          onChangeProfilePolicy={onChangeBrowserProfilePolicy}
        />
      ) : null}
    </section>
  );
}
