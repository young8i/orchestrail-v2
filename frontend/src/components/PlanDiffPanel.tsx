import { useMemo } from 'react';
import type { PlanVersionDetail } from '../api/writeTypes';

export interface PlanDiffPanelProps {
  previousPlan: PlanVersionDetail;
  latestPlan: PlanVersionDetail;
}

interface TestcaseDiffRow {
  id: string;
  acId: string;
  title: string;
  kind: 'ADDED' | 'REMOVED' | 'MODIFIED' | 'UNCHANGED';
  oldSteps: string[];
  newSteps: string[];
  oldExpected?: string;
  newExpected?: string;
}

export function buildTestcaseDiff(
  prevPlan: PlanVersionDetail,
  curPlan: PlanVersionDetail,
): TestcaseDiffRow[] {
  const prevMap = new Map(prevPlan.testcases.map((tc) => [tc.id, tc]));
  const curMap = new Map(curPlan.testcases.map((tc) => [tc.id, tc]));
  const ids = Array.from(new Set([...prevMap.keys(), ...curMap.keys()]));

  return ids.map((id) => {
    const oldTc = prevMap.get(id);
    const newTc = curMap.get(id);
    if (!oldTc && newTc) {
      return {
        id,
        acId: newTc.ac_id,
        title: newTc.title,
        kind: 'ADDED',
        oldSteps: [],
        newSteps: newTc.steps,
        newExpected: newTc.expected_result,
      };
    }
    if (oldTc && !newTc) {
      return {
        id,
        acId: oldTc.ac_id,
        title: oldTc.title,
        kind: 'REMOVED',
        oldSteps: oldTc.steps,
        newSteps: [],
        oldExpected: oldTc.expected_result,
      };
    }
    const changed =
      oldTc!.title !== newTc!.title ||
      oldTc!.expected_result !== newTc!.expected_result ||
      oldTc!.steps.join('\n') !== newTc!.steps.join('\n');
    return {
      id,
      acId: newTc!.ac_id,
      title: newTc!.title,
      kind: changed ? 'MODIFIED' : 'UNCHANGED',
      oldSteps: oldTc!.steps,
      newSteps: newTc!.steps,
      oldExpected: oldTc!.expected_result,
      newExpected: newTc!.expected_result,
    };
  });
}

export function PlanDiffPanel({ previousPlan, latestPlan }: PlanDiffPanelProps) {
  const diffRows = useMemo(
    () => buildTestcaseDiff(previousPlan, latestPlan),
    [previousPlan, latestPlan],
  );

  return (
    <div className="focus-panel bar-accent stack-12" data-testid="plan-diff-view">
      <h3 className="subsection-title">
        方案版本 Diff 对照（方案 {previousPlan.plan_no} → 方案 {latestPlan.plan_no}）
      </h3>
      <div className="diff-block">
        <div className="diff-line removed">
          − 方案 {previousPlan.plan_no}：{previousPlan.plan}
        </div>
        <div className="diff-line added">
          + 方案 {latestPlan.plan_no}：{latestPlan.plan}
        </div>
      </div>
      <div className="stack-8">
        {diffRows.map((row) => (
          <div key={row.id} className="diff-card" data-diff-kind={row.kind}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className="code-chip">{row.acId}</span>
              <strong>{row.title}</strong>
              <span
                className={`badge ${
                  row.kind === 'ADDED'
                    ? 'badge-ok'
                    : row.kind === 'REMOVED'
                      ? 'badge-danger'
                      : row.kind === 'MODIFIED'
                        ? 'badge-warn'
                        : 'badge-neutral'
                }`}
              >
                {row.kind === 'ADDED'
                  ? '+ 新增用例'
                  : row.kind === 'REMOVED'
                    ? '− 移除用例'
                    : row.kind === 'MODIFIED'
                      ? '~ 步骤/预期已变更'
                      : '未变更'}
              </span>
            </div>
            {row.kind !== 'UNCHANGED' ? (
              <div className="diff-block" style={{ marginTop: 6 }}>
                {row.oldSteps.map((st, idx) => (
                  <div key={`o-${idx}`} className="diff-line removed">
                    − {st}
                  </div>
                ))}
                {row.newSteps.map((st, idx) => (
                  <div key={`n-${idx}`} className="diff-line added">
                    + {st}
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}
