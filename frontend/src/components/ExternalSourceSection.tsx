import type { DuplicateSourceMatch, ExternalSourceInput } from '../api/writeTypes';

export interface ExternalSourceSectionProps {
  primarySource: ExternalSourceInput;
  extraSources: ExternalSourceInput[];
  duplicateMatches: DuplicateSourceMatch[];
  confirmSplit: boolean;
  splitReason: string;
  splitReasonError?: string;
  connectionLocked: boolean;
  onChangePrimary: (next: ExternalSourceInput) => void;
  onChangeExtras: (next: ExternalSourceInput[]) => void;
  onCheckDuplicates: () => Promise<void>;
  onChangeConfirmSplit: (checked: boolean) => void;
  onChangeSplitReason: (reason: string) => void;
  onOpenRelatedTask: (taskId: string) => void;
}

const EMPTY_EXTRA: ExternalSourceInput = {
  system: 'JIRA',
  space: 'MALL',
  kind: 'STORY',
  external_id: '',
};

/**
 * 外部来源手工登记区：严禁渲染 V2-096（刷新外部摘要）按钮。
 */
export function ExternalSourceSection({
  primarySource,
  extraSources,
  duplicateMatches,
  confirmSplit,
  splitReason,
  splitReasonError,
  connectionLocked,
  onChangePrimary,
  onChangeExtras,
  onCheckDuplicates,
  onChangeConfirmSplit,
  onChangeSplitReason,
  onOpenRelatedTask,
}: ExternalSourceSectionProps) {
  return (
    <section className="flat-section stack-12" aria-label="外部来源手工登记">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <h2 className="section-title">3. 外部单据来源手工登记（选填）</h2>
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          仅手工登记来源元数据与重复拆单检测，不拉取外部正文
        </span>
      </div>

      <div className="form-row-4">
        <div className="stack-4">
          <label htmlFor="primary-source-system" className="field-label">
            来源系统
          </label>
          <input
            id="primary-source-system"
            className="input mono"
            aria-label="主来源系统"
            value={primarySource.system}
            onChange={(e) => onChangePrimary({ ...primarySource, system: e.target.value })}
            placeholder="如 JIRA"
          />
        </div>
        <div className="stack-4">
          <label htmlFor="primary-source-space" className="field-label">
            项目空间
          </label>
          <input
            id="primary-source-space"
            className="input mono"
            aria-label="主来源空间"
            value={primarySource.space}
            onChange={(e) => onChangePrimary({ ...primarySource, space: e.target.value })}
            placeholder="如 MALL"
          />
        </div>
        <div className="stack-4">
          <label htmlFor="primary-source-kind" className="field-label">
            单据类型
          </label>
          <input
            id="primary-source-kind"
            className="input mono"
            aria-label="主来源类型"
            value={primarySource.kind}
            onChange={(e) => onChangePrimary({ ...primarySource, kind: e.target.value })}
            placeholder="如 STORY"
          />
        </div>
        <div className="stack-4">
          <label htmlFor="primary-source-id" className="field-label">
            外部编号
          </label>
          <input
            id="primary-source-id"
            className="input mono"
            aria-label="主来源编号"
            data-testid="primary-source-id-input"
            value={primarySource.external_id}
            onChange={(e) => onChangePrimary({ ...primarySource, external_id: e.target.value })}
            onBlur={() => void onCheckDuplicates()}
            placeholder="如 JIRA-4812"
          />
        </div>
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="check-duplicate-source-btn"
          disabled={connectionLocked || !primarySource.external_id.trim()}
          onClick={() => void onCheckDuplicates()}
        >
          检查同源重复任务
        </button>
        <button
          type="button"
          className="btn btn-subtle btn-sm"
          onClick={() => onChangeExtras([...extraSources, { ...EMPTY_EXTRA }])}
        >
          + 添加补充来源
        </button>
      </div>

      {extraSources.map((src, idx) => (
        <div key={idx} className="form-row-4">
          <input
            className="input mono"
            value={src.system}
            onChange={(e) =>
              onChangeExtras(
                extraSources.map((s, i) => (i === idx ? { ...s, system: e.target.value } : s)),
              )
            }
            placeholder="补充系统"
          />
          <input
            className="input mono"
            value={src.space}
            onChange={(e) =>
              onChangeExtras(
                extraSources.map((s, i) => (i === idx ? { ...s, space: e.target.value } : s)),
              )
            }
            placeholder="空间"
          />
          <input
            className="input mono"
            value={src.kind}
            onChange={(e) =>
              onChangeExtras(
                extraSources.map((s, i) => (i === idx ? { ...s, kind: e.target.value } : s)),
              )
            }
            placeholder="类型"
          />
          <input
            className="input mono"
            value={src.external_id}
            onChange={(e) =>
              onChangeExtras(
                extraSources.map((s, i) => (i === idx ? { ...s, external_id: e.target.value } : s)),
              )
            }
            placeholder="补充编号"
          />
        </div>
      ))}

      {duplicateMatches.length > 0 ? (
        <div
          className="focus-panel bar-warn stack-12"
          data-testid="duplicate-source-alert"
          style={{ background: 'var(--warn-soft)', borderColor: 'var(--warn-border)' }}
        >
          <div style={{ fontWeight: 600, color: 'var(--warn)' }}>
            检测到你有权查看的同源关联任务（重复拆单提醒）
          </div>
          <ul className="structured-missing-list">
            {duplicateMatches.map((m) => (
              <li
                key={m.task_id}
                className="missing-item-row"
                style={{ justifyContent: 'space-between' }}
              >
                <span>
                  <span className="code-chip" style={{ marginRight: 6 }}>
                    {m.task_id}
                  </span>
                  {m.title}（{m.owner_name} · {m.stage_label}）
                </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => onOpenRelatedTask(m.task_id)}
                >
                  查阅关联任务
                </button>
              </li>
            ))}
          </ul>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={confirmSplit}
              data-testid="confirm-split-checkbox"
              onChange={(e) => onChangeConfirmSplit(e.target.checked)}
            />
            <span>确认有意拆分独立任务</span>
          </label>
          {confirmSplit ? (
            <input
              className={`input ${splitReasonError ? 'input-error' : ''}`}
              data-testid="split-reason-input"
              value={splitReason}
              onChange={(e) => onChangeSplitReason(e.target.value)}
              placeholder="请填写拆分原因，如：拆分为独立子能力交付"
            />
          ) : null}
          {splitReasonError ? <div className="field-error">{splitReasonError}</div> : null}
        </div>
      ) : null}
    </section>
  );
}
