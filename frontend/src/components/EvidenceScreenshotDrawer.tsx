import { useEffect, useRef, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import { ApiError } from '../api/errors';
import type { CleanEvidencePreview } from '../api/executionNodeTypes';
import type { SanitizedScreenshotRef } from '../api/wave2Types';

export interface EvidenceScreenshotDrawerProps {
  open: boolean;
  roundNo: number;
  acId: string;
  testedCommitsSummary: string;
  screenshots: SanitizedScreenshotRef[];
  initialIndex?: number;
  apiClient: ReadOnlyApiClient;
  onClose: () => void;
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * 懒加载脱敏自测截图安全查看器：
 * - 仅经鉴权端点 GET /v2/evidence/{artifact_id}（Cache-Control: no-store）加载 evidence-clean 脱敏副本；
 * - 支持键盘左右方向键切换多图、Focus Trap 与 Escape 关闭并归还焦点；
 * - 切换图片、关闭抽屉或组件卸载时立即调用 URL.revokeObjectURL 释放内存，零残留。
 */
export function EvidenceScreenshotDrawer({
  open,
  roundNo,
  acId,
  testedCommitsSummary,
  screenshots,
  initialIndex = 0,
  apiClient,
  onClose,
}: EvidenceScreenshotDrawerProps) {
  const [activeIndex, setActiveIndex] = useState(initialIndex);
  const [loading, setLoading] = useState(false);
  const [preview, setPreview] = useState<CleanEvidencePreview | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);
  const activeBlobUrlRef = useRef<string | null>(null);

  const revokeCurrentBlob = () => {
    if (activeBlobUrlRef.current) {
      URL.revokeObjectURL(activeBlobUrlRef.current);
      activeBlobUrlRef.current = null;
    }
  };

  useEffect(() => {
    if (open) {
      setActiveIndex(Math.min(Math.max(0, initialIndex), Math.max(0, screenshots.length - 1)));
    } else {
      revokeCurrentBlob();
      setPreview(null);
      setErrorMsg(null);
    }
  }, [open, initialIndex, screenshots.length]);

  const currentItem = screenshots[activeIndex] ?? null;

  useEffect(() => {
    if (!open || !currentItem) return;
    const ctrl = new AbortController();
    setLoading(true);
    setErrorMsg(null);
    revokeCurrentBlob();
    setPreview(null);

    void apiClient
      .getEvidenceBlob(currentItem.id, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) {
          URL.revokeObjectURL(res.blobUrl);
          return;
        }
        activeBlobUrlRef.current = res.blobUrl;
        setPreview(res);
      })
      .catch((err) => {
        if (ctrl.signal.aborted || (err instanceof DOMException && err.name === 'AbortError')) {
          return;
        }
        if (err instanceof ApiError) {
          setErrorMsg(`${err.code}：${err.userMessage}`);
        } else {
          setErrorMsg('无法加载脱敏截图副本，请稍后重试。');
        }
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });

    return () => {
      ctrl.abort();
      revokeCurrentBlob();
    };
  }, [open, currentItem?.id, apiClient]);

  useEffect(() => {
    return () => {
      revokeCurrentBlob();
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    prevFocusRef.current = document.activeElement as HTMLElement | null;
    const timer = window.setTimeout(() => {
      const focusables = dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR);
      focusables?.[0]?.focus();
    }, 0);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key === 'ArrowLeft' && screenshots.length > 1) {
        e.preventDefault();
        setActiveIndex((idx) => (idx > 0 ? idx - 1 : screenshots.length - 1));
        return;
      }
      if (e.key === 'ArrowRight' && screenshots.length > 1) {
        e.preventDefault();
        setActiveIndex((idx) => (idx + 1 < screenshots.length ? idx + 1 : 0));
        return;
      }
      if (e.key === 'Tab' && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        );
        if (focusables.length === 0) return;
        const first = focusables[0]!;
        const last = focusables[focusables.length - 1]!;
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('keydown', onKeyDown);
      prevFocusRef.current?.focus();
    };
  }, [open, screenshots.length, onClose]);

  if (!open || screenshots.length === 0 || !currentItem) {
    return null;
  }

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      data-testid="evidence-screenshot-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className="evidence-modal stack-12"
        role="dialog"
        aria-modal="true"
        aria-labelledby="evidence-screenshot-title"
        data-testid="evidence-screenshot-drawer"
      >
        <div className="drawer-head">
          <div className="stack-6">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className="badge badge-ok" data-testid="evidence-clean-badge">
                ✓ 脱敏合格副本（evidence-clean）
              </span>
              <span className="code-chip mono">第 {roundNo} 轮</span>
              <span className="code-chip mono">{acId}</span>
              <span className="code-chip mono">{testedCommitsSummary}</span>
            </div>
            <h2 id="evidence-screenshot-title" className="section-title">
              {currentItem.title}{' '}
              <span className="mono tabular" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                ({activeIndex + 1}/{screenshots.length} · {currentItem.id})
              </span>
            </h2>
          </div>

          <button
            type="button"
            className="btn btn-subtle btn-sm"
            data-testid="close-evidence-drawer-btn"
            aria-label="关闭脱敏截图查看器"
            onClick={onClose}
          >
            关闭 (Esc)
          </button>
        </div>

        <div className="evidence-viewport" data-testid="evidence-screenshot-viewport">
          {loading ? (
            <div className="empty-state" data-testid="evidence-screenshot-loading">
              正在经鉴权只读端点加载脱敏截图副本（no-store）...
            </div>
          ) : errorMsg ? (
            <div
              className="callout-strip"
              role="alert"
              data-testid="evidence-screenshot-error"
              style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
            >
              {errorMsg}
            </div>
          ) : preview ? (
            <img
              src={preview.blobUrl}
              alt={`${acId} 脱敏自测截图：${currentItem.title}`}
              className="evidence-preview-img"
              data-testid="evidence-screenshot-img"
            />
          ) : null}
        </div>

        {currentItem.caption ? (
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{currentItem.caption}</div>
        ) : null}

        <div className="evidence-modal-footer">
          <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            端点：GET /v2/evidence/{currentItem.id} · Cache-Control: {preview?.cacheControl ?? 'no-store'}
          </div>
          {screenshots.length > 1 ? (
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                data-testid="evidence-prev-btn"
                onClick={() =>
                  setActiveIndex((idx) => (idx > 0 ? idx - 1 : screenshots.length - 1))
                }
              >
                ← 上一张
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                data-testid="evidence-next-btn"
                onClick={() =>
                  setActiveIndex((idx) => (idx + 1 < screenshots.length ? idx + 1 : 0))
                }
              >
                下一张 →
              </button>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

export default EvidenceScreenshotDrawer;
