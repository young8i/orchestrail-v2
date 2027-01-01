import { useEffect, useRef } from 'react';

export interface UnsavedLeaveDialogProps {
  open: boolean;
  label: string;
  busy?: boolean;
  connectionLocked?: boolean;
  hideSaveAction?: boolean;
  onSaveAndLeave: () => Promise<void>;
  onDiscardAndLeave: () => void;
  onCancel: () => void;
}

export function UnsavedLeaveDialog({
  open,
  label,
  busy = false,
  connectionLocked = false,
  hideSaveAction = false,
  onSaveAndLeave,
  onDiscardAndLeave,
  onCancel,
}: UnsavedLeaveDialogProps) {
  const primaryBtnRef = useRef<HTMLButtonElement | null>(null);
  const stayBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    if (hideSaveAction) {
      stayBtnRef.current?.focus();
    } else {
      primaryBtnRef.current?.focus();
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onCancel();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, hideSaveAction, onCancel]);

  if (!open) return null;

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      data-testid="unsaved-leave-dialog"
      onClick={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        className="modal-card stack-16"
        role="dialog"
        aria-modal="true"
        aria-labelledby="unsaved-leave-title"
      >
        <div className="stack-8">
          <h2 id="unsaved-leave-title" className="section-title">
            {hideSaveAction ? '确认放弃未提交的修改并离开？' : '离开前是否保存草稿？'}
          </h2>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
            {hideSaveAction
              ? `当前「${label}」存在尚未提交的配置或临时凭据。若确认离开，未提交内容与内存中的密码输入将被立即清零（绝不写入 URL 或本地存储）。`
              : `当前「${label}」存在尚未保存的修改。若直接离开，未保存内容将被丢弃（不会自动写入 URL 或本地存储）。`}
          </p>
        </div>

        <div className="modal-actions">
          {!hideSaveAction ? (
            <button
              ref={primaryBtnRef}
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy || connectionLocked}
              data-testid="unsaved-save-leave-btn"
              onClick={() => void onSaveAndLeave()}
            >
              {busy ? '正在保存草稿...' : '保存草稿并离开'}
            </button>
          ) : null}
          <button
            type="button"
            className="btn btn-danger-outline btn-sm"
            disabled={busy}
            data-testid="unsaved-discard-leave-btn"
            onClick={onDiscardAndLeave}
          >
            放弃修改并离开
          </button>
          <button
            ref={stayBtnRef}
            type="button"
            className={hideSaveAction ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm'}
            disabled={busy}
            data-testid="unsaved-stay-btn"
            onClick={onCancel}
          >
            {hideSaveAction ? '继续编辑' : '留在当前页'}
          </button>
        </div>
      </div>
    </div>
  );
}
