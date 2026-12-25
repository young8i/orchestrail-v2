import type { PlanTestcaseItem } from '../api/writeTypes';
import { LockIcon } from './Icons';

export interface TestcaseCardItemProps {
  testcase: PlanTestcaseItem;
  canEditFull: boolean;
  supplementMode: boolean;
  onUpdate: (patch: Partial<PlanTestcaseItem>) => void;
}

export function TestcaseCardItem({
  testcase,
  canEditFull,
  supplementMode,
  onUpdate,
}: TestcaseCardItemProps) {
  return (
    <article className="focus-panel stack-8" data-testid={`testcase-item-${testcase.ac_id}`}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <span className="code-chip">{testcase.ac_id}</span>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          {testcase.id}
        </span>
        {supplementMode ? (
          <span className="badge badge-neutral">
            <LockIcon size={12} /> 目标与预期锁定
          </span>
        ) : null}
      </div>

      {canEditFull ? (
        <input
          className="input"
          aria-label={`${testcase.ac_id} 用例标题`}
          value={testcase.title}
          onChange={(e) => onUpdate({ title: e.target.value })}
          placeholder="用例标题"
        />
      ) : (
        <strong>{testcase.title}</strong>
      )}

      <div className="stack-8">
        <label htmlFor={`tc-steps-${testcase.id}`} style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          测试步骤（每行一步）
        </label>
        {canEditFull || supplementMode ? (
          <textarea
            id={`tc-steps-${testcase.id}`}
            className="input mono"
            rows={3}
            data-testid={`tc-steps-${testcase.ac_id}`}
            value={testcase.steps.join('\n')}
            onChange={(e) => onUpdate({ steps: e.target.value.split('\n') })}
          />
        ) : (
          <ol style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
            {testcase.steps.map((s, si) => (
              <li key={si}>{s}</li>
            ))}
          </ol>
        )}
      </div>

      <div className="stack-8">
        <label htmlFor={`tc-exp-${testcase.id}`} style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          预期结果
        </label>
        {canEditFull ? (
          <input
            id={`tc-exp-${testcase.id}`}
            className="input"
            value={testcase.expected_result}
            onChange={(e) => onUpdate({ expected_result: e.target.value })}
            placeholder="可验证预期表现"
          />
        ) : (
          <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{testcase.expected_result}</div>
        )}
      </div>
    </article>
  );
}
