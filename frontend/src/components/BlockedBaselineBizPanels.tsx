import { useState, type ReactNode } from 'react';
import type { OpenDecision, TaskDetailCore } from '../api/types';
import type {
  BaselineImpactDecisionContext,
  BizImpactDecisionContext,
  Wave2DecisionPayload,
} from '../api/wave2Types';
import type { DecisionActionType } from '../api/writeTypes';

interface SharedBlockedSubPanelProps {
  task: TaskDetailCore;
  decision: OpenDecision;
  disabled: boolean;
  conflictBox: ReactNode;
  onResolve: (
    decisionId: string,
    action: DecisionActionType,
    reason?: string,
    payload?: Wave2DecisionPayload,
  ) => Promise<void>;
}

/** F-14: 目标基线前进影响确认子面板 */
export function BaselineImpactBlockedPanel({
  task,
  decision,
  disabled,
  conflictBox,
  onResolve,
}: SharedBlockedSubPanelProps) {
  const [reason, setReason] = useState('');
  const [strategy, setStrategy] = useState<'CONFIRM_ADJUSTMENT' | 'REPLAN' | ''>('');
  const [localError, setLocalError] = useState<string | null>(null);

  const baseline: BaselineImpactDecisionContext = decision.context?.baseline_impact ?? {
    impact_level: 'UNKNOWN_IMPACT',
    repo_changes: [
      {
        repo_key: 'shop-web',
        old_baseline: 'a31f02c',
        new_baseline: 'c91e40b',
        affected_commits: ['b78a112', 'c91e40b'],
        affected_files: ['src/pages/OrderList.tsx', 'src/api/orderQuery.ts'],
        diff_summary: '目标分支合入分页参数重构，与本次精确查询入参重叠',
      },
    ],
    plan_adjustment_summary: '合并新分页参数结构并补测分页重置边界',
    affected_testcases: ['TC-1', 'TC-2'],
  };

  const isUnknown = baseline.impact_level === 'UNKNOWN_IMPACT';
  const effectiveStrategy =
    strategy || (!isUnknown ? (baseline.recommended_strategy ?? 'CONFIRM_ADJUSTMENT') : '');

  const handleSubmit = async () => {
    if (!effectiveStrategy) {
      setLocalError('影响不明时严禁静默继续，请先显式选择同步策略。');
      return;
    }
    setLocalError(null);
    await onResolve(decision.id, effectiveStrategy, reason.trim() || undefined, {
      sync_strategy: effectiveStrategy,
      confirmed_extra_tests: baseline.affected_testcases,
    });
  };

  return (
    <section
      className="focus-panel bar-warn stack-12"
      data-testid="blocked-panel-baseline-impact"
      aria-label="目标基线前进影响确认"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <span className="badge badge-warn">开发期受阻 · 目标基线前进影响确认</span>
          <span
            className={`badge ${isUnknown ? 'badge-danger' : 'badge-warn'}`}
            data-testid="baseline-impact-level"
          >
            {isUnknown ? '影响不明 · 严禁静默放行' : '明确有影响'}
          </span>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          待办 #{decision.todo_version} · state v{task.state_version}
        </span>
      </div>

      <h2 className="section-title">{decision.title}</h2>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>仓库</th>
              <th>旧基线 → 新基线</th>
              <th>受影响提交 / 文件</th>
              <th>差异摘要</th>
            </tr>
          </thead>
          <tbody>
            {baseline.repo_changes.map((chg) => (
              <tr key={chg.repo_key}>
                <td className="mono">
                  <strong>{chg.repo_key}</strong>
                </td>
                <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                  {chg.old_baseline} → {chg.new_baseline}
                </td>
                <td className="mono">
                  <div>{chg.affected_commits.join(', ')}</div>
                  <div style={{ color: 'var(--text-muted)' }}>{chg.affected_files.join(', ')}</div>
                </td>
                <td>{chg.diff_summary}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="callout-strip">
        方案调整建议：{baseline.plan_adjustment_summary} · 受影响完整用例：
        <span className="mono">{baseline.affected_testcases.join('、') || '无'}</span>
      </div>

      <fieldset className="stack-8" style={{ border: 'none', padding: 0, margin: 0 }}>
        <legend className="field-label">选择同步策略（必填）</legend>
        <label className="option-card">
          <input
            type="radio"
            name="baseline-strategy"
            value="CONFIRM_ADJUSTMENT"
            data-testid="baseline-strategy-adjust"
            disabled={disabled}
            checked={effectiveStrategy === 'CONFIRM_ADJUSTMENT'}
            onChange={() => {
              setStrategy('CONFIRM_ADJUSTMENT');
              setLocalError(null);
            }}
          />
          <div>
            <strong>按建议调整并补测（基于新基线继续开发）</strong>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              确认上述方案差异与受影响用例重测，不扩大仓库写权限。
            </div>
          </div>
        </label>
        <label className="option-card">
          <input
            type="radio"
            name="baseline-strategy"
            value="REPLAN"
            data-testid="baseline-strategy-replan"
            disabled={disabled}
            checked={effectiveStrategy === 'REPLAN'}
            onChange={() => {
              setStrategy('REPLAN');
              setLocalError(null);
            }}
          />
          <div>
            <strong>暂停并重新规划排查（待人工核对新基线）</strong>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              暂停受影响仓写入，等待核对冲突或重新拟定方案。
            </div>
          </div>
        </label>
      </fieldset>

      {conflictBox}

      <div className="stack-8">
        <label htmlFor="baseline-reason" className="field-label">
          核对说明（选填）
        </label>
        <input
          id="baseline-reason"
          className="input"
          data-testid="baseline-reason-input"
          disabled={disabled}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="记录对新基线变更的核对依据"
        />
        {localError ? <div className="field-error">{localError}</div> : null}
      </div>

      <div>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          data-testid="baseline-submit-btn"
          disabled={disabled || !effectiveStrategy}
          onClick={() => void handleSubmit()}
        >
          {effectiveStrategy === 'REPLAN' ? '确认暂停并重新规划' : '确认基线调整并继续'}
        </button>
      </div>
    </section>
  );
}

/** F-15: 跨业务影响评估与做法选择子面板 */
export function BizImpactBlockedPanel({
  decision,
  disabled,
  conflictBox,
  onResolve,
}: SharedBlockedSubPanelProps) {
  const [selectedOptionId, setSelectedOptionId] = useState('');
  const [reason, setReason] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  const biz: BizImpactDecisionContext = decision.context?.biz_impact ?? {
    affected_modules: [
      {
        module_name: '售后退款检索',
        stakeholders: '客服与履约团队',
        behavior_diff: '订单号精确查询将跳过模糊前缀扫描',
        related_apis: ['GET /api/v1/orders', 'GET /api/v1/refunds/search'],
      },
    ],
    evidence_summary: '调用链分析命中 2 个共享查询接口',
    unknown_points: ['历史导出脚本是否依赖模糊订单号入参'],
    options: [
      {
        id: 'opt-compat',
        title: '新增 exact_order_no 参数并保留旧模糊参数兼容',
        description: '仅订单列表使用新精确字段，售后检索行为不变',
        extra_tests: ['TC-COMPAT-1 售后模糊查询回归'],
        residual_risk: '接口存在双参数需后续治理清理',
        recommended: true,
      },
      {
        id: 'opt-strict',
        title: '统一将 order_no 收敛为精确匹配',
        description: '全业务统一切换，需同步通知客服侧',
        extra_tests: ['TC-STRICT-1 全链路精确匹配回归'],
        residual_risk: '依赖模糊查询的旧脚本将查不到数据',
      },
    ],
  };

  const handleSubmit = async () => {
    if (!selectedOptionId) {
      setLocalError('请先选择一个具体技术做法后再提交。');
      return;
    }
    if (!reason.trim()) {
      setLocalError('请填写选择该做法的理由说明，以便留存审计依据。');
      return;
    }
    setLocalError(null);
    const chosen = biz.options.find((o) => o.id === selectedOptionId);
    await onResolve(decision.id, 'SELECT_OPTION', reason.trim(), {
      selected_option_id: selectedOptionId,
      confirmed_extra_tests: chosen?.extra_tests ?? [],
    });
  };

  return (
    <section
      className="focus-panel bar-warn stack-12"
      data-testid="blocked-panel-biz-impact"
      aria-label="跨业务影响评估与做法选择"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <span className="badge badge-warn">开发期受阻 · 跨业务影响评估与做法选择</span>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          待办 #{decision.todo_version} · 确认做法绝不扩大仓库写权限
        </span>
      </div>

      <h2 className="section-title">{decision.title}</h2>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>受影响业务模块</th>
              <th>使用方</th>
              <th>行为差异</th>
              <th>关联接口</th>
            </tr>
          </thead>
          <tbody>
            {biz.affected_modules.map((mod) => (
              <tr key={mod.module_name}>
                <td>
                  <strong>{mod.module_name}</strong>
                </td>
                <td>{mod.stakeholders}</td>
                <td>{mod.behavior_diff}</td>
                <td className="mono">{mod.related_apis.join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="callout-strip">
        依据：{biz.evidence_summary}
        {biz.unknown_points.length > 0 ? ` · 未知点：${biz.unknown_points.join('；')}` : ''}
      </div>

      <fieldset className="stack-8" style={{ border: 'none', padding: 0, margin: 0 }}>
        <legend className="field-label">可选技术方案 / 做法（单选）</legend>
        {biz.options.map((opt) => (
          <label
            key={opt.id}
            className={`option-card ${selectedOptionId === opt.id ? 'selected' : ''}`}
            data-testid={`biz-option-${opt.id}`}
          >
            <input
              type="radio"
              name="biz-impact-option"
              value={opt.id}
              disabled={disabled}
              checked={selectedOptionId === opt.id}
              onChange={() => {
                setSelectedOptionId(opt.id);
                setLocalError(null);
              }}
            />
            <div className="stack-8" style={{ gap: 4 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <strong>{opt.title}</strong>
                {opt.recommended ? <span className="badge badge-accent">推荐</span> : null}
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{opt.description}</div>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                补测范围：<span className="mono">{opt.extra_tests.join('、') || '无'}</span> · 残余风险：{opt.residual_risk}
              </div>
            </div>
          </label>
        ))}
      </fieldset>

      {conflictBox}

      <div className="stack-8">
        <label htmlFor="biz-rationale" className="field-label">
          选择该做法的理由说明（必填）
        </label>
        <input
          id="biz-rationale"
          className="input"
          data-testid="biz-rationale-input"
          disabled={disabled}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="说明选择该技术方案与接受残余风险的依据"
        />
        {localError ? <div className="field-error">{localError}</div> : null}
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          data-testid="biz-submit-btn"
          disabled={disabled || !selectedOptionId}
          onClick={() => void handleSubmit()}
        >
          确认所选做法与补测用例
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="biz-pause-btn"
          disabled={disabled}
          onClick={() => {
            const optId = selectedOptionId || biz.options[0]?.id || 'opt-compat';
            const chosen = biz.options.find((o) => o.id === optId);
            void onResolve(
              decision.id,
              'PAUSE_TASK',
              reason.trim() || '暂停待补充排查细节',
              {
                selected_option_id: optId,
                confirmed_extra_tests: chosen?.extra_tests ?? [],
              },
            );
          }}
        >
          暂停待我排查细节
        </button>
      </div>
    </section>
  );
}
