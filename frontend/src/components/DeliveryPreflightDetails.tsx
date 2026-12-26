import type { DeliveryPreflightResponse } from '../api/wave2Types';
import { PreviousMrBranchCards } from './PreviousMrBranchCards';

export interface DeliveryPreflightDetailsProps {
  preflight: DeliveryPreflightResponse;
  expectedHash: string;
  hasBindingDrift: boolean;
  resolvedDecisionId: string | null;
  expandHash: boolean;
  onToggleExpandHash: () => void;
  onRecheckPreviousMr?: () => void;
  recheckDisabled?: boolean;
}

export function DeliveryPreflightDetails({
  preflight,
  expectedHash,
  hasBindingDrift,
  resolvedDecisionId,
  expandHash,
  onToggleExpandHash,
  onRecheckPreviousMr,
  recheckDisabled = false,
}: DeliveryPreflightDetailsProps) {
  const isReal = preflight.delivery_mode.toUpperCase() === 'REAL';
  return (
    <div className="stack-12" data-testid="preflight-result-box">
      {hasBindingDrift ? (
        <div
          className="callout-strip stack-8"
          role="alert"
          data-testid="binding-hash-drift-alert"
          style={{
            background: 'var(--danger-soft)',
            color: 'var(--danger)',
            border: '1px solid var(--danger-border)',
          }}
        >
          <div style={{ fontWeight: 600 }}>
            ✕ 检测到 binding_hash 绑定指纹漂移 · 已锁止交付提交（APPROVAL_BINDING_INVALIDATED）
          </div>
          <div className="kv-list">
            <div className="kv-k">期望绑定指纹</div>
            <div className="kv-v mono" data-testid="expected-binding-hash">
              {expectedHash}
            </div>
            <div className="kv-k">实际预检指纹</div>
            <div className="kv-v mono" data-testid="actual-binding-hash">
              {preflight.binding_hash}
            </div>
          </div>
          <div style={{ fontSize: 12 }}>
            受测提交、目标分支 Head 或权限状态已变化，请先重读任务并点击「重建预检绑定」刷新后再确认。
          </div>
        </div>
      ) : (
        <div className="kv-list">
          <div className="kv-k">预检 / 待办编号</div>
          <div className="kv-v mono">
            {preflight.preflight_id} · decision: {resolvedDecisionId ?? '尚未建立待办'}
          </div>
          <div className="kv-k">绑定指纹</div>
          <div className="kv-v" style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className="code-chip" data-testid="preflight-binding-hash">
              {expandHash ? preflight.binding_hash : `${preflight.binding_hash.slice(0, 24)}...`}
            </span>
            <button type="button" className="btn btn-subtle btn-sm" onClick={onToggleExpandHash}>
              {expandHash ? '收起指纹' : '展开完整指纹'}
            </button>
          </div>
          <div className="kv-k">预检有效期</div>
          <div className="kv-v mono">{preflight.expires_at}</div>
        </div>
      )}

      <ul className="check-list" data-testid="preflight-checks-list">
        <li className="check-row">
          <span>自动化测试全部通过</span>
          <span className={preflight.checks_summary.automated_test === 'PASS' ? 'st-ok' : 'st-danger'}>
            {preflight.checks_summary.automated_test === 'PASS' ? '✓ 通过' : preflight.checks_summary.automated_test}
          </span>
        </li>
        <li className="check-row">
          <span>独立 Agent 审查通过</span>
          <span className={preflight.checks_summary.independent_review === 'PASS' ? 'st-ok' : 'st-danger'}>
            {preflight.checks_summary.independent_review === 'PASS' ? '✓ 通过' : preflight.checks_summary.independent_review}
          </span>
        </li>
        <li className="check-row">
          <span>项目可选检查通过</span>
          <span className={preflight.checks_summary.optional_checks === 'PASS' ? 'st-ok' : 'st-danger'}>
            {preflight.checks_summary.optional_checks === 'PASS' ? '✓ 通过' : preflight.checks_summary.optional_checks}
          </span>
        </li>
        <li className="check-row">
          <span>脱敏隔离原件无阻塞</span>
          <span className={!preflight.checks_summary.quarantine_blocked ? 'st-ok' : 'st-danger'}>
            {!preflight.checks_summary.quarantine_blocked ? '✓ 无阻塞原件' : '✕ 存在未放行隔离原件'}
          </span>
        </li>
        <li className="check-row">
          <span>本人全仓交付权限核验</span>
          <span className={preflight.checks_summary.owner_permissions_ok ? 'st-ok' : 'st-danger'}>
            {preflight.checks_summary.owner_permissions_ok ? '✓ 权限齐全' : '✕ 缺仓权限阻塞'}
          </span>
        </li>
        {isReal && preflight.checks_summary.owner_acceptance_access_ok !== undefined ? (
          <li className="check-row">
            <span>本人三合一验收访问资格核验</span>
            <span className={preflight.checks_summary.owner_acceptance_access_ok ? 'st-ok' : 'st-danger'}>
              {preflight.checks_summary.owner_acceptance_access_ok ? '✓ 三项访问权齐全' : '✕ 缺少验收访问权'}
            </span>
          </li>
        ) : null}
        {isReal && preflight.checks_summary.previous_mr_check_ok !== undefined ? (
          <li className="check-row">
            <span>再交付原 MR 四分支核验（无他人提交覆盖）</span>
            <span className={preflight.checks_summary.previous_mr_check_ok ? 'st-ok' : 'st-danger'}>
              {preflight.checks_summary.previous_mr_check_ok ? '✓ 原 MR 状态安全' : '✕ 原 MR 阻塞待处理'}
            </span>
          </li>
        ) : null}
      </ul>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>仓库</th>
              <th>交付动作</th>
              <th>受测提交</th>
              <th>目标分支 / 冻结 Head</th>
              <th>交付权限</th>
            </tr>
          </thead>
          <tbody>
            {preflight.repositories.map((repo) => (
              <tr key={repo.repo_key}>
                <td className="mono">
                  <strong>{repo.repo_key}</strong>
                </td>
                <td>
                  <span
                    className={
                      repo.action_kind === 'PLANNED_NOOP'
                        ? 'st-muted'
                        : isReal
                          ? 'st-accent'
                          : 'st-sim'
                    }
                  >
                    {repo.action_kind === 'PLANNED_NOOP' ? '无需改动（无空 MR）' : repo.action_kind}
                  </span>
                </td>
                <td className="mono">{repo.tested_commit}</td>
                <td className="mono">
                  {repo.target_branch} @ {repo.frozen_target_head}
                </td>
                <td>
                  <span className={repo.has_delivery_permission ? 'st-ok' : 'st-danger'}>
                    {repo.has_delivery_permission ? '✓ 有权限' : '✕ 缺权限'}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {isReal ? (
        <PreviousMrBranchCards
          repositories={preflight.repositories}
          onRecheck={onRecheckPreviousMr}
          recheckDisabled={recheckDisabled}
        />
      ) : null}

      {preflight.blocking_items.length > 0 ? (
        <div className="callout-strip" style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}>
          预检阻塞项：{preflight.blocking_items.join('；')}
        </div>
      ) : null}
    </div>
  );
}
