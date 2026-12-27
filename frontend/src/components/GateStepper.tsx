export type GateStageKey = 'plan' | 'verify' | 'deliver' | 'accept';

export interface GateStepperProps {
  stageLabel: string;
  decisionType?: string | null;
  hasBlockedOrReturned?: boolean;
}

interface GateStepDef {
  key: GateStageKey;
  num: string;
  title: string;
}

/**
 * 严格对齐 DESIGN.md §5.2 与 v2-3-ui-spec.md §1 的四阶段受控闸门定义：
 * 1. 方案与用例 → 2. 开发与验证 → 3. 整单交付 → 4. 本人验收
 */
const GATE_STEPS: GateStepDef[] = [
  { key: 'plan', num: '1', title: '方案与用例' },
  { key: 'verify', num: '2', title: '开发与验证' },
  { key: 'deliver', num: '3', title: '整单交付' },
  { key: 'accept', num: '4', title: '本人验收' },
];

export function resolveCurrentGateIndex(
  stageLabel: string,
  decisionType?: string | null,
): number {
  if (stageLabel.includes('已验收') || stageLabel.includes('已完成')) {
    return 4;
  }
  if (
    decisionType === 'PLAN_CONFIRM' ||
    decisionType === 'STEPS_SUPPLEMENT_CONFIRM' ||
    stageLabel.includes('方案') ||
    stageLabel.includes('草稿') ||
    stageLabel.includes('准入')
  ) {
    return 0;
  }
  if (
    decisionType === 'ACCEPTANCE_DECIDE' ||
    decisionType === 'OWNER_ACCEPTANCE' ||
    stageLabel.includes('待用户验收') ||
    stageLabel.includes('待验收')
  ) {
    return 3;
  }
  if (
    decisionType === 'DELIVERY_CONFIRM' ||
    decisionType === 'DELIVERY_CONFIRM_REAL' ||
    decisionType === 'DELIVERY_CONFIRM_SIMULATION' ||
    decisionType === 'NOOP_CLOSE_CONFIRM' ||
    stageLabel.includes('交付')
  ) {
    return 2;
  }
  return 1;
}

export function GateStepper({
  stageLabel,
  decisionType,
  hasBlockedOrReturned = false,
}: GateStepperProps) {
  const activeIdx = resolveCurrentGateIndex(stageLabel, decisionType);

  return (
    <ol
      className="stepper-inline"
      aria-label="四阶段受控闸门进度"
      data-testid="gate-stepper"
    >
      {GATE_STEPS.map((step, idx) => {
        const isDone = idx < activeIdx;
        const isActive = idx === activeIdx;
        const cls = [
          'stepper-inline-item',
          isDone ? 'done' : '',
          isActive ? 'active' : '',
          isActive && hasBlockedOrReturned ? 'warn' : '',
        ]
          .filter(Boolean)
          .join(' ');

        return (
          <li
            key={step.key}
            className={cls}
            aria-current={isActive ? 'step' : undefined}
          >
            {idx > 0 ? (
              <span className="stepper-inline-sep" aria-hidden="true">
                —
              </span>
            ) : null}
            <span>
              {step.num}. {step.title}
              {isDone ? ' ✓' : isActive ? '（当前）' : ''}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
