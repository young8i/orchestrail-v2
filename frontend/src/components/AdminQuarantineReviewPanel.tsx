import { useEffect, useRef, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import { ApiError } from '../api/errors';
import type {
  QuarantineArtifactDetail,
  VerifyQuarantineCopyRequest,
} from '../api/wave2Types';
import { GuardBanner } from './GuardBanner';

export interface AdminQuarantineReviewPanelProps {
  actorId: string;
  canReviewQuarantine: boolean;
  connectionLocked: boolean;
  writeBusy: boolean;
  apiClient: ReadOnlyApiClient;
  onVerifyCopy: (
    artifactId: string,
    body: VerifyQuarantineCopyRequest,
  ) => Promise<void>;
}

/**
 * F-27 独立安全人员隔离原件受限只读复查视图（capabilities.can_review_quarantine）：
 * - 严禁提供任何下载/导出按钮或 <a download> 链接；
 * - 强制展示禁止复制/导出提示、水印与 Cache-Control: no-store 防缓存标识；
 * - 卸载/切走/切换材料时立即清空内存中的受限原件内容。
 */
export function AdminQuarantineReviewPanel({
  actorId,
  canReviewQuarantine,
  connectionLocked,
  writeBusy,
  apiClient,
  onVerifyCopy,
}: AdminQuarantineReviewPanelProps) {
  const [artifactIdInput, setArtifactIdInput] = useState('ART-QUAR-1024');
  const [artifact, setArtifact] = useState<QuarantineArtifactDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [reviewNote, setReviewNote] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);
  const [copyBlockedNotice, setCopyBlockedNotice] = useState(false);

  // 持有内存引用以便卸载或切走时显式清零
  const volatilePayloadRef = useRef<string | null>(null);

  useEffect(() => {
    return () => {
      volatilePayloadRef.current = null;
      setArtifact(null);
    };
  }, []);

  if (!canReviewQuarantine) {
    return (
      <GuardBanner
        variant="forbidden"
        code="QUARANTINE_OWNER_FORBIDDEN"
        title="无独立安全人员隔离原件复查权限"
        description="隔离原件仅可由另行授权的独立安全人员（can_review_quarantine）受限只读复查，严禁任务本人与本轮开发者查看。"
        testId="quarantine-forbidden-banner"
      />
    );
  }

  const clearVolatileMemory = () => {
    volatilePayloadRef.current = null;
    setArtifact(null);
    setReviewNote('');
    setLocalError(null);
  };

  const handleLoadArtifact = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const targetId = artifactIdInput.trim();
    if (!targetId) {
      setLocalError('请输入待复查的隔离材料 ID。');
      return;
    }
    clearVolatileMemory();
    setLoading(true);
    setLoadError(null);
    try {
      const res = await apiClient.getQuarantineArtifact(targetId);
      volatilePayloadRef.current = res.restricted_preview_text ?? null;
      setArtifact(res);
    } catch (err) {
      if (err instanceof ApiError) {
        setLoadError(err);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleDecision = async (passed: boolean) => {
    if (!artifact) return;
    if (!reviewNote.trim()) {
      setLocalError('请填写安全复查核验结论与依据。');
      return;
    }
    setLocalError(null);
    await onVerifyCopy(artifact.artifact_id, {
      replacement_artifact_id: artifact.replacement_artifact_id ?? `CLEAN-${artifact.artifact_id}`,
      step_id: artifact.step_id,
      tested_commits_hash: artifact.tested_commits_hash,
      passed,
      review_note: reviewNote.trim(),
    });
    // 复查提交完成后立即清空原件内存，避免滞留
    clearVolatileMemory();
  };

  const blockCopyAndContext = (e: React.SyntheticEvent) => {
    e.preventDefault();
    setCopyBlockedNotice(true);
  };

  return (
    <section
      className="focus-panel bar-danger stack-12"
      data-testid="admin-quarantine-review-panel"
      aria-label="独立安全人员隔离原件受限只读复查视图"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div>
          <h2 className="section-title">隔离原件受限只读复查视图（独立安全人员专享）</h2>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            GET /v2/quarantine/{'{artifact_id}'} · Cache-Control: no-store · 离页自动清空内存
          </div>
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <span className="badge badge-danger" data-testid="quarantine-no-copy-badge">
            禁止复制 / 严禁下载与导出
          </span>
          <span className="code-chip" data-testid="quarantine-no-store-badge">
            Cache-Control: no-store
          </span>
        </div>
      </div>

      <form
        className="search-toolbar"
        onSubmit={(e) => void handleLoadArtifact(e)}
        data-testid="quarantine-load-form"
      >
        <label htmlFor="quarantine-artifact-id" className="field-label">
          隔离材料 ID
        </label>
        <input
          id="quarantine-artifact-id"
          className="input mono"
          style={{ maxWidth: 260 }}
          data-testid="quarantine-artifact-id-input"
          value={artifactIdInput}
          onChange={(e) => setArtifactIdInput(e.target.value)}
          placeholder="例如：ART-QUAR-1024"
        />
        <button
          type="submit"
          className="btn btn-secondary btn-sm"
          data-testid="load-quarantine-artifact-btn"
          disabled={loading}
        >
          {loading ? '正在受限读取...' : '受限只读加载原件'}
        </button>
        {artifact ? (
          <button
            type="button"
            className="btn btn-subtle btn-sm"
            data-testid="clear-quarantine-memory-btn"
            onClick={clearVolatileMemory}
          >
            立即关闭并清空内存
          </button>
        ) : null}
      </form>

      {loadError ? (
        <GuardBanner
          variant="forbidden"
          code={`${loadError.status || 'NET'} · ${loadError.code}`}
          title={loadError.userMessage}
          description={loadError.guidance}
          testId="quarantine-load-error"
        />
      ) : null}

      {artifact ? (
        <div className="stack-12" data-testid="quarantine-artifact-detail">
          <div className="kv-list">
            <div className="kv-k">关联任务 / Run</div>
            <div className="kv-v mono">
              {artifact.task_id} · {artifact.run_id} · step {artifact.step_id}
            </div>
            <div className="kv-k">受测提交哈希</div>
            <div className="kv-v mono">{artifact.tested_commits_hash}</div>
            <div className="kv-k">隔离原因</div>
            <div className="kv-v" style={{ color: 'var(--danger)', fontWeight: 500 }}>
              {artifact.sanitization_reason}
            </div>
            <div className="kv-k">命中敏感类型</div>
            <div className="kv-v mono">
              {(artifact.sensitive_categories ?? ['敏感脱敏存疑']).join(' · ')}
            </div>
            <div className="kv-k">补采脱敏副本</div>
            <div className="kv-v">
              <span className="code-chip">
                {artifact.replacement_artifact_id ?? '待补采'}
              </span>{' '}
              {artifact.replacement_summary ?? '已按原受测提交与 step_id 补采脱敏副本'}
            </div>
          </div>

          {/* 受限只读原件预览容器（平铺水印 + 禁右键 + 禁选区复制 + 零下载导出） */}
          <div
            className="quarantine-restricted-box"
            data-testid="quarantine-restricted-viewer"
            onContextMenu={blockCopyAndContext}
            onCopy={blockCopyAndContext}
            onCut={blockCopyAndContext}
            onDragStart={blockCopyAndContext}
          >
            <div className="quarantine-watermark" aria-hidden="true">
              {`${actorId} · 禁止复制/导出 · no-store · 仅限安全复查`}
            </div>
            <div style={{ position: 'relative', zIndex: 1 }}>
              <div style={{ fontSize: 12, color: 'var(--danger)', fontWeight: 600, marginBottom: 6 }}>
                受限只读原件摘要（禁止复制、右键保存、截屏外传与本地缓存；离开本页即自动清空内存）
              </div>
              <pre
                className="mono"
                data-testid="quarantine-restricted-content"
                style={{ margin: 0, whiteSpace: 'pre-wrap', fontSize: 12 }}
              >
                {artifact.restricted_preview_text ?? '（当前原件无可显示文本片段，仅核对脱敏替换副本绑定关系）'}
              </pre>
            </div>
          </div>

          {copyBlockedNotice ? (
            <div className="field-error" data-testid="quarantine-copy-blocked-notice">
              已拦截复制/右键操作：隔离原件严禁复制、保存或导出。
            </div>
          ) : null}

          <div className="stack-8">
            <label htmlFor="quarantine-review-note" className="field-label">
              安全复查核验结论说明（必填）
            </label>
            <input
              id="quarantine-review-note"
              className="input"
              data-testid="quarantine-review-note-input"
              disabled={connectionLocked || writeBusy}
              value={reviewNote}
              onChange={(e) => setReviewNote(e.target.value)}
              placeholder="例如：已核对补采副本绑定原 step_id 且脱敏彻底，同意放行交付"
            />
            {localError ? <div className="field-error">{localError}</div> : null}
          </div>

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              data-testid="quarantine-verify-pass-btn"
              disabled={connectionLocked || writeBusy}
              onClick={() => void handleDecision(true)}
            >
              复查放行（合格脱敏副本已核验）
            </button>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              data-testid="quarantine-verify-reject-btn"
              disabled={connectionLocked || writeBusy}
              onClick={() => void handleDecision(false)}
            >
              维持隔离（副本仍不合格，继续阻塞）
            </button>
          </div>
        </div>
      ) : (
        <div className="empty-state">
          输入隔离材料 ID 点击「受限只读加载原件」进行核查；页面严格不提供任何下载/导出按钮，卸载或切换页签时立即清空内存。
        </div>
      )}
    </section>
  );
}
