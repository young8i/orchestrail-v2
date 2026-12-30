import type { ApiError } from '../api/errors';
import type { PreviewMode } from '../api/types';
import type { AcceptancePreviewService } from '../api/wave3Types';
import { CountdownClock } from './CountdownClock';

export interface AcceptanceLeaseCardProps {
  previewService: AcceptancePreviewService;
  previewMode?: PreviewMode;
  previewAccessible: boolean;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onRestartService: (leaseId: string) => Promise<void>;
}

/**
 * 24h 验收服务保留期独立时钟与原版本重启五态面板（F-35、V2-010、D4）：
 * 五态严格互斥：PROVISIONING | READY | STOPPED_EXPIRED | RESTARTING | RESTORE_BLOCKED
 * 硬红线 D4：遇到 RESTORE_BLOCKED 或 422 SNAPSHOT_RESTORE_UNAVAILABLE 时仅展示明确阻塞原因与
 * 人工/运维重建说明，绝不渲染任何降级至最新分支或脏环境的按钮。
 */
export function AcceptanceLeaseCard({
  previewService,
  previewMode,
  previewAccessible,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onRestartService,
}: AcceptanceLeaseCardProps) {
  const isHeadless =
    previewMode === 'HEADLESS_CHECKS_ONLY' || previewService.status === 'NOT_APPLICABLE';
  if (isHeadless) {
    return (
      <section
        className="focus-panel stack-12"
        data-testid="acceptance-lease-card"
        data-lease-status="NOT_APPLICABLE"
        aria-label="无可视化预览验收说明"
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
          <h3 className="subsection-title">无可视化预览（仅构建与单测验收）</h3>
          <span className="badge badge-neutral mono">HEADLESS_CHECKS_ONLY</span>
        </div>
        <div style={{ fontSize: 13, color: 'var(--text-secondary)' }} data-testid="lease-state-headless">
          本项目配置为纯无头构建与单测验收模式，不启动业务 Web 预览服务，也不计 24h 预览租约；请依据上方脱敏命令日志、测试审查报告与全部必要 MR 完成本人验收决定。
        </div>
      </section>
    );
  }

  const isSnapshotErr = writeError?.code === 'SNAPSHOT_RESTORE_UNAVAILABLE';
  const effectiveStatus = isSnapshotErr ? 'RESTORE_BLOCKED' : previewService.status;
  const disabled = connectionLocked || isViewingHistory || readOnly || writeBusy;

  const missingItems =
    (writeError?.code === 'SNAPSHOT_RESTORE_UNAVAILABLE' &&
      Array.isArray(writeError.details?.missing_items)
      ? writeError.details.missing_items
      : previewService.missing_items) ?? [];

  const barClass =
    effectiveStatus === 'RESTORE_BLOCKED'
      ? 'bar-danger'
      : effectiveStatus === 'STOPPED_EXPIRED'
        ? 'bar-warn'
        : effectiveStatus === 'READY'
          ? 'bar-ok'
          : 'bar-accent';

  return (
    <section
      className={`focus-panel ${barClass} stack-12`}
      data-testid="acceptance-lease-card"
      data-lease-status={effectiveStatus}
      aria-label="验收服务 24h 租约与原版本重启"
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <h3 className="subsection-title">验收服务租约（24h 独立时钟）</h3>
        <span className="code-chip">{previewService.lease_id}</span>
      </div>

      <div className="kv-list">
        <div className="kv-k">受测提交摘要</div>
        <div className="kv-v mono">{previewService.tested_commits_hash}</div>
        <div className="kv-k">原版快照标识</div>
        <div className="kv-v mono" data-testid="lease-snapshot-ref">
          {previewService.snapshot_manifest_ref}
        </div>
      </div>

      {effectiveStatus === 'PROVISIONING' ? (
        <div className="stack-8" data-testid="lease-state-provisioning">
          <span className="badge badge-accent">◌ 验收服务准备中（就绪后开始计 24 小时）</span>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            服务健康检查通过并写入 <span className="mono">ready_at</span> 后自动开始独立 24h 倒计时。
          </div>
          <button type="button" className="btn btn-secondary btn-sm" disabled>
            打开受测业务系统 ↗（准备中）
          </button>
        </div>
      ) : null}

      {effectiveStatus === 'READY' ? (
        <div className="stack-8" data-testid="lease-state-ready">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className="st-ok">✓ 运行中</span>
            <CountdownClock
              kind="lease"
              expiresAt={previewService.expires_at}
              remainingSeconds={previewService.remaining_seconds}
              testId="lease-24h-clock"
            />
          </div>
          {previewAccessible && previewService.preview_path ? (
            <a
              href={previewService.preview_path}
              target="_blank"
              rel="noreferrer noopener"
              className="btn btn-secondary btn-sm"
              data-testid="open-preview-service-link"
            >
              打开受测业务系统 ↗
            </a>
          ) : (
            <div
              className="callout-strip"
              role="alert"
              style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
            >
              缺少受测业务系统访问权限，预览地址已隐藏。
            </div>
          )}
        </div>
      ) : null}

      {effectiveStatus === 'STOPPED_EXPIRED' ? (
        <div className="stack-8" data-testid="lease-state-stopped-expired">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className="badge badge-warn">服务已停服</span>
            <CountdownClock kind="lease" remainingSeconds={0} testId="lease-24h-clock" />
          </div>
          <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            24h 验收服务保留期已满并自动停服；<strong>脱敏测试报告与全部 MR 仍完整保留</strong>，任务保持待验收且不重置 2/5/10 日逾期计数。
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            按原版快照重启严格还原 <span className="mono">{previewService.snapshot_manifest_ref}</span>，
            <strong>不会拉取目标分支最新代码，不会重建 MR</strong>。
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
            data-testid="restart-original-service-btn"
            disabled={disabled || !previewAccessible || !previewService.can_restart}
            onClick={() => void onRestartService(previewService.lease_id)}
          >
            {writeBusy ? '正在按原快照重启...' : '按原受测版本重启服务'}
          </button>
        </div>
      ) : null}

      {effectiveStatus === 'RESTARTING' ? (
        <div className="stack-8" data-testid="lease-state-restarting">
          <span className="badge badge-accent">◌ 正在按原快照还原容器与数据…</span>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            正在基于 <span className="mono">{previewService.snapshot_manifest_ref}</span> 重建受测环境，就绪后自动重新计 24h。
          </div>
          <button type="button" className="btn btn-secondary btn-sm" disabled>
            正在按原快照还原中…
          </button>
        </div>
      ) : null}

      {effectiveStatus === 'RESTORE_BLOCKED' ? (
        <div
          className="branch-card branch-danger stack-8"
          role="alert"
          data-testid="lease-state-restore-blocked"
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
            <strong style={{ color: 'var(--danger)' }}>✕ 无法按原受测版本还原服务（已阻塞）</strong>
            <span className="code-chip">SNAPSHOT_RESTORE_UNAVAILABLE</span>
          </div>
          <div style={{ fontSize: 13, color: 'var(--text-primary)' }}>
            {previewService.restore_unavailable_reason ??
              writeError?.userMessage ??
              '原执行节点离线或原受测版本镜像/配置/测试数据快照不可还原。'}
          </div>
          {missingItems.length > 0 ? (
            <ul className="structured-missing-list" data-testid="restore-missing-items">
              {missingItems.map((item) => (
                <li key={item} className="missing-item-row">
                  <span className="st-danger">✕</span>
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          ) : null}
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            合规约束（D4 / V2-089）：平台绝不提供降级至目标分支最新代码或共享脏环境的替代启动入口。请联系运维恢复原快照与执行节点，或在确认受测范围后按合规流程退回原版重新验证。
          </div>
        </div>
      ) : null}
    </section>
  );
}
