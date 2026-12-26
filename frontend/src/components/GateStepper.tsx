export type GateStageKey = 'plan' | 'verify_deliver' | 'accept' | 'done';

export interface GateStepperProps {
  stageLabel: string;
  decisionType?: string | null;
  hasBlockedOrReturned?: boolean;
}

interface GateStepDef {
  key: GateStageKey;
  num: string;
  title: string;
  sub: string;
}

const GATE_STEPS: GateStepDef[] = [
  { key: 'plan', num: '1', title: '方案与用例', sub: '范围、用例与基线' },
  { key: 'verify_deliver', num: '2', title: '开发验证与整单交付', sub: '测修、独立审查、整单确认' },
  { key: 'accept', num: '3', title: '本人三合一验收', sub: '系统 + 报告 + 逐仓 MR' },
  { key: 'done', num: '4', title: '已验收完成', sub: '只读跟踪合并进度' },
];

export function resolveCurrentGateIndex(
  stageLabel: string,
  decisionType?: string | null,
): number {
  if (decisionType === 'PLAN_CONFIRM' || stageLabel.includes('方案')) {
    return 0;
  }
  if (
    decisionType === 'DELIVERY_CONFIRM' ||
    decisionType === 'DELIVERY_CONFIRM_REAL' ||
    decisionType === 'DELIVERY_CONFIRM_SIMULATION' ||
    stageLabel.includes('交付') ||
    stageLabel.includes('修复') ||
    stageLabel.includes('退回')
  ) {
    return 1;
  }
  if (
    decisionType === 'ACCEPTANCE_DECIDE' ||
    decisionType === 'OWNER_ACCEPTANCE' ||
    stageLabel.includes('待用户验收') ||
    stageLabel.includes('待验收')
  ) {
    return 2;
  }
  if (stageLabel.includes('已验收') || stageLabel.includes('已完成') || stageLabel.includes('完成')) {
    return 3;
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
      className="stepper"
      aria-label="三阶段闸门进度"
      style={{ listStyle: 'none', margin: '0 0 18px 0' }}
      data-testid="gate-stepper"
    >
      {GATE_STEPS.map((step, idx) => {
        const isDone = idx < activeIdx;
        const isActive = idx === activeIdx;
        const cls = [
          'step-item',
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
            <span className="step-num" aria-hidden="true">
              {isDone ? '✓' : step.num}
            </span>
            <div className="step-text">
              <div className="step-title">{step.title}</div>
              <div className="step-sub">{step.sub}</div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
