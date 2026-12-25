import type { AcceptanceCriterionDraft } from '../api/writeTypes';

export interface AcceptanceCriteriaDraftEditorProps {
  criteria: AcceptanceCriterionDraft[];
  errorMessage?: string;
  onChange: (next: AcceptanceCriterionDraft[]) => void;
}

export function AcceptanceCriteriaDraftEditor({
  criteria,
  errorMessage,
  onChange,
}: AcceptanceCriteriaDraftEditorProps) {
  return (
    <section className="flat-section stack-12" aria-label="验收条件编辑器">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <h2 className="section-title">2. 可验证验收条件（A1 / A2 ...）</h2>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="add-ac-btn"
          onClick={() =>
            onChange([...criteria, { id: `A${criteria.length + 1}`, title: '', expected: '' }])
          }
        >
          + 添加验收条件
        </button>
      </div>

      {errorMessage ? (
        <div className="field-error" data-testid="field-error-ac">
          {errorMessage}
        </div>
      ) : null}

      <div className="stack-12">
        {criteria.map((item, idx) => (
          <div key={idx} className="focus-panel stack-8" data-testid={`ac-draft-row-${idx}`}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
              <span className="code-chip">A{idx + 1}</span>
              {criteria.length > 1 ? (
                <button
                  type="button"
                  className="btn btn-subtle btn-sm"
                  onClick={() => onChange(criteria.filter((_, i) => i !== idx))}
                >
                  删除
                </button>
              ) : null}
            </div>
            <input
              className="input"
              aria-label={`验收条件 A${idx + 1} 标题`}
              data-testid={`ac-title-${idx}`}
              value={item.title}
              onChange={(e) => {
                const val = e.target.value;
                onChange(criteria.map((c, i) => (i === idx ? { ...c, title: val } : c)));
              }}
              placeholder="用户可验证的结果，如：输入完整订单号仅返回对应订单"
            />
            <input
              className="input"
              aria-label={`验收条件 A${idx + 1} 预期表现`}
              data-testid={`ac-expected-${idx}`}
              value={item.expected}
              onChange={(e) => {
                const val = e.target.value;
                onChange(criteria.map((c, i) => (i === idx ? { ...c, expected: val } : c)));
              }}
              placeholder="预期表现，如：列表仅显示 1 条命中记录且分页重置为第 1 页"
            />
          </div>
        ))}
      </div>
    </section>
  );
}
