import type { OpenDecision } from '../api/types';
import type { DecisionActionType } from '../api/writeTypes';

export interface DecisionMetaSpec {
  badgeText: string;
  primaryLabel: string;
  primaryAction: DecisionActionType;
  secondaryLabel: string;
  secondaryAction: DecisionActionType;
  cancelLabel: string;
  cancelAction: DecisionActionType;
  barClass: string;
  badgeClass: string;
  isSimPrimary?: boolean;
}

export function resolveDecisionMeta(
  decision: OpenDecision | null,
  stageLabel: string,
  modifyRepoCount: number,
): DecisionMetaSpec {
  if (!decision) {
    return {
      badgeText: stageLabel || '当前无待办决定',
      primaryLabel: '当前无可提交决定',
      primaryAction: 'CONFIRM',
      secondaryLabel: '查看交付台账',
      secondaryAction: 'REJECT_REPLAN',
      cancelLabel: '刷新状态',
      cancelAction: 'CANCEL',
      barClass: 'bar-ok',
      badgeClass: 'badge-ok',
    };
  }

  switch (decision.decision_type) {
    case 'PLAN_CONFIRM':
      return {
        badgeText: '第 ① 次决定 · 方案与用例',
        primaryLabel:
          modifyRepoCount > 0
            ? `确认方案、用例并开始修改 ${modifyRepoCount} 个仓库`
            : '确认方案和用例并开始实现',
        primaryAction: 'CONFIRM',
        secondaryLabel: '退回重拟',
        secondaryAction: 'REJECT_REPLAN',
        cancelLabel: '取消本轮',
        cancelAction: 'CANCEL',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    case 'STEPS_SUPPLEMENT_CONFIRM':
      return {
        badgeText: '局部重确认 · 仅变化测试步骤',
        primaryLabel: '重新确认变化的完整用例',
        primaryAction: 'CONFIRM',
        secondaryLabel: '撤销步骤补充',
        secondaryAction: 'CANCEL',
        cancelLabel: '保留待核对',
        cancelAction: 'CANCEL',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    case 'ADD_REPO_CONFIRM':
      return {
        badgeText: '受阻确认 · 增补仓库',
        primaryLabel: '仅确认新增仓库与补测变化',
        primaryAction: 'CONFIRM',
        secondaryLabel: '拒绝，原仓另提方案',
        secondaryAction: 'REJECT',
        cancelLabel: '暂缓处理',
        cancelAction: 'CANCEL',
        barClass: 'bar-warn',
        badgeClass: 'badge-warn',
      };
    case 'BASELINE_IMPACT_CONFIRM':
      return {
        badgeText: '受阻确认 · 目标基线前进',
        primaryLabel: '按选定同步策略确认继续',
        primaryAction: 'CONFIRM_ADJUSTMENT',
        secondaryLabel: '暂停并重新规划',
        secondaryAction: 'REPLAN',
        cancelLabel: '暂缓处理',
        cancelAction: 'CANCEL',
        barClass: 'bar-warn',
        badgeClass: 'badge-warn',
      };
    case 'BIZ_IMPACT_CONFIRM':
      return {
        badgeText: '受阻确认 · 跨业务影响做法',
        primaryLabel: '确认所选做法与补测范围',
        primaryAction: 'SELECT_OPTION',
        secondaryLabel: '暂停待我排查',
        secondaryAction: 'PAUSE_TASK',
        cancelLabel: '暂缓处理',
        cancelAction: 'CANCEL',
        barClass: 'bar-warn',
        badgeClass: 'badge-warn',
      };
    case 'NOOP_CLOSE_CONFIRM':
      return {
        badgeText: '无需改动结案确认',
        primaryLabel: '确认无需改动并结案（无空 MR）',
        primaryAction: 'CONFIRM_NOOP_CLOSE',
        secondaryLabel: '退回澄清目标',
        secondaryAction: 'RETURN_CLARIFY',
        cancelLabel: '保留待复核',
        cancelAction: 'CANCEL',
        barClass: 'bar-ok',
        badgeClass: 'badge-ok',
      };
    case 'DELIVERY_CONFIRM_SIMULATION':
      return {
        badgeText: '模拟交付确认 · 零远端写入',
        primaryLabel: '确认执行模拟交付（不写入远端）',
        primaryAction: 'CONFIRM_SIMULATION',
        secondaryLabel: '退回修改',
        secondaryAction: 'RETURN_TO_FIX',
        cancelLabel: '取消交付',
        cancelAction: 'CANCEL_DELIVERY',
        barClass: 'bar-sim',
        badgeClass: 'badge-sim',
        isSimPrimary: true,
      };
    case 'DELIVERY_CONFIRM_REAL':
      return {
        badgeText: '真实受控交付 · 批准 24h 有效',
        primaryLabel:
          modifyRepoCount > 0
            ? `确认真实交付 ${modifyRepoCount} 个仓库并生成 MR`
            : '确认真实交付并生成 MR',
        primaryAction: 'CONFIRM_REAL_DELIVERY',
        secondaryLabel: '返回修改',
        secondaryAction: 'RETURN_TO_FIX',
        cancelLabel: '取消本轮交付',
        cancelAction: 'CANCEL_DELIVERY',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    case 'DELIVERY_CONFIRM':
      return {
        badgeText: '第 ② 次决定 · 整单交付确认',
        primaryLabel: '一次确认整单交付',
        primaryAction: 'CONFIRM',
        secondaryLabel: '返回修改',
        secondaryAction: 'RETURN_TO_FIX',
        cancelLabel: '取消本轮',
        cancelAction: 'CANCEL_DELIVERY',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    case 'ACCEPTANCE_DECIDE':
      return {
        badgeText: '第 ③ 次决定 · 本人三合一验收',
        primaryLabel: '确认验收通过（完成本任务）',
        primaryAction: 'ACCEPT_PASS',
        secondaryLabel: '验收不通过，退回原版修复',
        secondaryAction: 'REJECT_RETURN',
        cancelLabel: '放弃本轮验收',
        cancelAction: 'ABANDON_ACCEPTANCE',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    case 'OWNER_ACCEPTANCE':
      return {
        badgeText: '第 ③ 次决定 · 本人亲自验收',
        primaryLabel: '验收通过，完成任务',
        primaryAction: 'CONFIRM',
        secondaryLabel: '验收不通过，补充失败场景',
        secondaryAction: 'RETURN_TO_FIX',
        cancelLabel: '保留现场待复核',
        cancelAction: 'CANCEL',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    default:
      return {
        badgeText: `待确认决定 · ${decision.decision_type}`,
        primaryLabel: '提交当前决定',
        primaryAction: 'CONFIRM',
        secondaryLabel: '退回修改',
        secondaryAction: 'REJECT_REPLAN',
        cancelLabel: '取消',
        cancelAction: 'CANCEL',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
  }
}
