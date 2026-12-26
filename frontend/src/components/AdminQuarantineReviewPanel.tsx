import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import { ApiError } from '../api/errors';
import type {
  QuarantineArtifactDetail,
  QuarantineCopyPreview,
  RestrictedArtifactItem,
  VerifyQuarantineCopyRequest,
} from '../api/wave2Types';
import { AdminQuarantineQueueTable } from './AdminQuarantineQueueTable';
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
 * - 通过 GET /v2/quarantine 加载服务端真实待复查队列，绝不自造 CLEAN-* 或虚构材料 ID；
 * - 通过 GET /v2/quarantine/{id} 读取受限 JSON，通过 ?copy=true 读取脱敏替代副本 PNG；
 * - 严禁任何下载/导出按钮或 <a download>，带禁止复制水印与 Cache-Control: no-store；
 * - 卸载/切走/切换材料/提交完成后立即清空内存并 revokeObjectURL。
 */
export function AdminQuarantineReviewPanel({
  actorId,
  canReviewQuarantine,
  connectionLocked,
  writeBusy,
  apiClient,
  onVerifyCopy,
}: AdminQuarantineReviewPanelProps) {
  const [queue, setQueue] = useState<RestrictedArtifactItem[]>([]);
  const [queueLoading, setQueueLoading] = useState(false);
  const [artifactIdInput, setArtifactIdInput] = useState('');
  const [artifact, setArtifact] = useState<QuarantineArtifactDetail | null>(null);
  const [copyPreview, setCopyPreview] = useState<QuarantineCopyPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [reviewNote, setReviewNote] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);
  const [copyBlockedNotice, setCopyBlockedNotice] = useState(false);

  const volatilePayloadRef = useRef<string | null>(null);
  const copyBlobUrlRef = useRef<string | null>(null);

  const revokeCopyPreview = useCallback(() => {
    if (copyBlobUrlRef.current) {
      if (typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(copyBlobUrlRef.current);
      }
      copyBlobUrlRef.current = null;
    }
    setCopyPreview(null);
  }, []);

  const clearVolatileMemory = useCallback(() => {
    volatilePayloadRef.current = null;
    revokeCopyPreview();
    setArtifact(null);
    setReviewNote('');
    setLocalError(null);
  }, [revokeCopyPreview]);

  const loadQueue = useCallback(async () => {
    if (!canReviewQuarantine) return;
    setQueueLoading(true);
    try {
      const items = await apiClient.getQuarantineQueue();
      setQueue(items);
      if (items.length > 0 && !artifactIdInput) {
        setArtifactIdInput(items[0]!.artifact_id);
      }
    } catch {
      setQueue([]);
    } finally {
      setQueueLoading(false);
    }
  }, [apiClient, artifactIdInput, canReviewQuarantine]);

  useEffect(() => {
    void loadQueue();
    return () => {
      volatilePayloadRef.current = null;
      if (copyBlobUrlRef.current) {
        if (typeof URL.revokeObjectURL === 'function') {
          URL.revokeObjectURL(copyBlobUrlRef.current);
        }
        copyBlobUrlRef.current = null;
      }
      setArtifact(null);
      setCopyPreview(null);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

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

  const loadArtifactById = async (targetId: string) => {
    const trimmed = targetId.trim();
    if (!trimmed) {
      setLocalError('请从待复查队列选择或输入真实隔离材料 ID。');
      return;
    }
    clearVolatileMemory();
    setArtifactIdInput(trimmed);
    setLoading(true);
    setLoadError(null);
    try {
      const res = await apiClient.getQuarantineArtifact(trimmed);
      volatilePayloadRef.current = res.restricted_preview_text ?? null;
      setArtifact(res);
      if (res.replacement_artifact_id) {
        try {
          const preview = await apiClient.getQuarantineCopyBlob(trimmed);
          if (preview) {
            copyBlobUrlRef.current = preview.blobUrl;
            setCopyPreview(preview);
          }
        } catch {
          // 副本预览暂不可用时不影响受限原件信息展示
        }
      }
    } catch (err) {
      if (err instanceof ApiError) setLoadError(err);
    } finally {
      setLoading(false);
    }
  };

  const handleDecision = async (passed: boolean) => {
    if (!artifact) return;
    if (!artifact.replacement_artifact_id) {
      setLocalError('服务端尚未生成真实补采脱敏副本 ID（replacement_artifact_id），严禁自造 ID，请等待补采。');
      return;
    }
    if (!reviewNote.trim()) {
      setLocalError('请填写安全复查核验结论与依据。');
      return;
    }
    setLocalError(null);
    await onVerifyCopy(artifact.artifact_id, {
      replacement_artifact_id: artifact.replacement_artifact_id,
      step_id: artifact.step_id,
      tested_commits_hash: artifact.tested_commits_hash,
      passed,
      review_note: reviewNote.trim(),
    });
    clearVolatileMemory();
    void loadQueue();
  };

  const blockCopyAndContext = (e: React.SyntheticEvent) => {
    e.preventDefault();
    setCopyBlockedNotice(true);
  };

  const hasReplacementCopy = Boolean(artifact?.replacement_artifact_id);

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
            GET /v2/quarantine · GET /v2/quarantine/{'{id}'}（?copy=true 核对副本 PNG）· 离页自动清内存
          </div>
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <span className="badge badge-danger" data-testid="quarantine-no-copy-badge">
            禁止复制 / 严禁下载与导出
          </span>
          <span className="code-chip" data-testid="quarantine-no-store-badge">
            Cache-Control: {copyPreview?.cacheControl ?? artifact?.cache_control ?? 'no-store'}
          </span>
        </div>
      </div>

      <AdminQuarantineQueueTable
        queue={queue}
        queueLoading={queueLoading}
        loadingArtifact={loading}
        onRefreshQueue={() => void loadQueue()}
        onSelectArtifact={(id) => void loadArtifactById(id)}
      />

      <form
        className="search-toolbar"
        onSubmit={(e) => {
          e.preventDefault();
          void loadArtifactById(artifactIdInput);
        }}
        data-testid="quarantine-load-form"
      >
        <label htmlFor="quarantine-artifact-id" className="field-label">
          材料 ID
        </label>
        <input
          id="quarantine-artifact-id"
          className="input mono"
          style={{ maxWidth: 260 }}
          data-testid="quarantine-artifact-id-input"
          value={artifactIdInput}
          onChange={(e) => setArtifactIdInput(e.target.value)}
          placeholder="从上方队列选择或输入真实 artifact_id"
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
              {hasReplacementCopy ? (
                <>
                  <span className="code-chip" data-testid="quarantine-replacement-id">
                    {artifact.replacement_artifact_id}
                  </span>{' '}
                  {artifact.replacement_summary ?? '已按原 step_id 与受测提交补采脱敏副本'}
                </>
              ) : (
                <span className="st-warn" data-testid="quarantine-no-replacement-notice">
                  尚未生成补采脱敏副本，请等待系统按原受测提交补采后再核验（严禁自造副本 ID）
                </span>
              )}
            </div>
          </div>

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
            <div style={{ position: 'relative', zIndex: 1 }} className="stack-12">
              <div>
                <div style={{ fontSize: 12, color: 'var(--danger)', fontWeight: 600, marginBottom: 6 }}>
                  受限只读原件文本摘要（禁止复制、右键保存与本地缓存；离页即清空内存）
                </div>
                <pre
                  className="mono"
                  data-testid="quarantine-restricted-content"
                  style={{ margin: 0, whiteSpace: 'pre-wrap', fontSize: 12 }}
                >
                  {artifact.restricted_preview_text ?? '（无原件文本摘要）'}
                </pre>
              </div>
              {copyPreview ? (
                <div data-testid="quarantine-copy-png-box">
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', fontWeight: 600, marginBottom: 6 }}>
                    补采脱敏副本预览（?copy=true · 禁右键/无下载 · CSP: {copyPreview.csp ?? "default-src 'none'"}）
                  </div>
                  <img
                    src={copyPreview.blobUrl}
                    alt="补采脱敏副本受限只读预览"
                    draggable={false}
                    data-testid="quarantine-copy-png-img"
                    style={{ maxWidth: '100%', maxHeight: 280, borderRadius: 6, border: '1px solid var(--border-strong)', pointerEvents: 'none' }}
                  />
                </div>
              ) : null}
            </div>
          </div>

          {copyBlockedNotice ? (
            <div className="field-error" data-testid="quarantine-copy-blocked-notice">
              已拦截复制/右键操作：隔离原件与副本严禁复制、保存或导出。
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
              disabled={connectionLocked || writeBusy || !hasReplacementCopy}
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
              disabled={connectionLocked || writeBusy || !hasReplacementCopy}
              onClick={() => void handleDecision(true)}
            >
              复查放行（合格脱敏副本已核验）
            </button>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              data-testid="quarantine-verify-reject-btn"
              disabled={connectionLocked || writeBusy || !hasReplacementCopy}
              onClick={() => void handleDecision(false)}
            >
              维持隔离（副本仍不合格，继续阻塞）
            </button>
          </div>
        </div>
      ) : (
        <div className="empty-state">
          从上方服务端待复查队列选择真实材料 ID 进行核查；页面严格不提供任何下载/导出按钮，卸载或切换页签时立即清空内存。
        </div>
      )}
    </section>
  );
}
