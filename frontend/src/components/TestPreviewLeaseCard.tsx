import type { TestPreviewLease } from '../api/wave2Types';

function isSafePreviewPath(previewPath: string): boolean {
  return previewPath.startsWith('/preview/');
}

export function TestPreviewLeaseCard({ lease }: { lease: TestPreviewLease }) {
  const isActive = lease.status.toUpperCase() === 'ACTIVE';
  const safePath = isSafePreviewPath(lease.preview_path)
    ? lease.preview_path
    : `/preview/${encodeURIComponent(lease.lease_id)}/`;

  return (
    <div
      className="focus-panel bar-accent stack-8"
      data-testid="test-preview-lease-card"
      style={{ padding: '12px 16px' }}
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <strong style={{ fontSize: 13 }}>隔离测试预览入口（本人鉴权反代）</strong>
          <span className={`badge ${isActive ? 'badge-ok' : 'badge-warn'}`}>
            {isActive ? '租约有效' : '租约已过期'}
          </span>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          有效期至 {lease.expires_at}
        </span>
      </div>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 12,
          flexWrap: 'wrap',
        }}
      >
        <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
          租约 <span className="code-chip">{lease.lease_id}</span>
          {lease.tested_commits_hash ? (
            <>
              {' '}· 受测提交 <span className="code-chip">{lease.tested_commits_hash}</span>
            </>
          ) : null}
          {lease.note ? ` · ${lease.note}` : ''}
        </div>
        {isActive ? (
          <a
            href={safePath}
            target="_blank"
            rel="noreferrer noopener"
            className="btn btn-secondary btn-sm"
            data-testid="test-preview-link"
          >
            打开隔离预览（{safePath}） ↗
          </a>
        ) : (
          <span className="st-muted" style={{ fontSize: 12 }}>
            租约已失效，不可访问
          </span>
        )}
      </div>
    </div>
  );
}
