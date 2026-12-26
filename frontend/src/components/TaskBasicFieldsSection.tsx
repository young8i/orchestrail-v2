export interface TaskBasicFieldsSectionProps {
  projectId: string;
  taskType: string;
  title: string;
  goal: string;
  deliveryMode: 'SIMULATION' | 'REAL';
  titleError?: string;
  goalError?: string;
  onChangeProject: (v: string) => void;
  onChangeTaskType: (v: string) => void;
  onChangeTitle: (v: string) => void;
  onChangeGoal: (v: string) => void;
  onChangeDeliveryMode: (v: 'SIMULATION' | 'REAL') => void;
}

export function TaskBasicFieldsSection({
  projectId,
  taskType,
  title,
  goal,
  deliveryMode,
  titleError,
  goalError,
  onChangeProject,
  onChangeTaskType,
  onChangeTitle,
  onChangeGoal,
  onChangeDeliveryMode,
}: TaskBasicFieldsSectionProps) {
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
            value={projectId}
            onChange={(e) => onChangeProject(e.target.value)}
          >
            <option value="mall-core">mall-core（核心商城项目）</option>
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
          placeholder="例如：订单列表支持按完整订单号精确查询"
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
        <span className="field-label">交付模式（V2-2 默认模拟交付）</span>
        <div className="filter-chips" role="radiogroup" aria-label="交付模式选择">
          <button
            type="button"
            role="radio"
            aria-checked={deliveryMode === 'SIMULATION'}
            className={`chip-btn ${deliveryMode === 'SIMULATION' ? 'active' : ''}`}
            data-testid="delivery-mode-sim-btn"
            onClick={() => onChangeDeliveryMode('SIMULATION')}
          >
            模拟交付（SIMULATION · 零远端写入）
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={deliveryMode === 'REAL'}
            className={`chip-btn ${deliveryMode === 'REAL' ? 'active' : ''}`}
            data-testid="delivery-mode-real-btn"
            onClick={() => onChangeDeliveryMode('REAL')}
          >
            正式交付（REAL · V2-3 启用）
          </button>
        </div>
      </div>
    </section>
  );
}
