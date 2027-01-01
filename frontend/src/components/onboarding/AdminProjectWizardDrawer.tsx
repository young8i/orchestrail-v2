import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../api/errors';
import type {
  AdminAvailableMember,
  AdminAvailableNode,
  AdminProjectDetail,
  CreateAdminProjectRequest,
  RemoteInspectRequest,
  RemoteInspectResponse,
  UpdateAdminProjectRequest,
} from '../../api/projectOnboardingTypes';
import type { DirtyDraftGuard } from '../../state/workspaceTypes';
import { UnsavedLeaveDialog } from '../UnsavedLeaveDialog';
import { AdminProjectCommandStep } from './AdminProjectCommandStep';
import { AdminProjectCredentialStep } from './AdminProjectCredentialStep';
import { AdminProjectRepoStep } from './AdminProjectRepoStep';
import {
  buildCreateProjectPayload,
  buildUpdateProjectPayload,
  createDraftFromDetail,
  createEmptyWizardDraft,
  wipeDraftTokens,
  type WizardDraftState,
} from './onboardingHelpers';
import { validateStep1, validateStep2, validateStep3 } from './onboardingValidators';
import { forSubmission, ProjectEditError, rebaseProjectDraft } from './onboardingEdits';

export interface AdminProjectWizardDrawerProps {
  open: boolean;
  mode: 'create' | 'edit';
  initialStep?: 1 | 2 | 3;
  editingDetail: AdminProjectDetail | null;
  allowedIntranetOrigins: string[];
  availableNodes: AdminAvailableNode[];
  availableMembers: AdminAvailableMember[];
  connectionLocked: boolean;
  busy: boolean;
  registerDirtyGuard: (guard: DirtyDraftGuard | null) => void;
  onCreate: (body: CreateAdminProjectRequest) => Promise<AdminProjectDetail>;
  onUpdate: (projectId: string, body: UpdateAdminProjectRequest) => Promise<AdminProjectDetail>;
  onInspectRemote: (
    mode: 'create' | 'edit',
    projectId: string | null,
    body: RemoteInspectRequest,
  ) => Promise<RemoteInspectResponse>;
  onReloadDetail: (projectId: string) => Promise<AdminProjectDetail | null>;
  onRequestRotate: () => void;
  onSaved: (saved: AdminProjectDetail) => void;
  onClose: () => void;
}

const FOCUSABLE_SEL =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function AdminProjectWizardDrawer({
  open,
  mode,
  initialStep = 1,
  editingDetail,
  allowedIntranetOrigins,
  availableNodes,
  availableMembers,
  connectionLocked,
  busy,
  registerDirtyGuard,
  onCreate,
  onUpdate,
  onInspectRemote,
  onReloadDetail,
  onRequestRotate,
  onSaved,
  onClose,
}: AdminProjectWizardDrawerProps) {
  const [step, setStep] = useState<1 | 2 | 3>(initialStep);
  const [draft, setDraft] = useState<WizardDraftState>(() =>
    mode === 'edit' && editingDetail
      ? createDraftFromDetail(editingDetail)
      : createEmptyWizardDraft(availableNodes, availableMembers),
  );
  const [dirty, setDirty] = useState(false);
  const [confirmCloseOpen, setConfirmCloseOpen] = useState(false);
  const [validationErrors, setValidationErrors] = useState<string[]>([]);
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const [editBase, setEditBase] = useState(editingDetail);
  const [reloading, setReloading] = useState(false);
  const [staleReloadNotice, setStaleReloadNotice] = useState<string | null>(null);

  const drawerRef = useRef<HTMLElement | null>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);

  const wipeAndClose = useCallback(() => {
    setDraft((prev) => wipeDraftTokens(prev));
    setDirty(false);
    setConfirmCloseOpen(false);
    setValidationErrors([]);
    setSubmitError(null);
    setStaleReloadNotice(null);
    registerDirtyGuard(null);
    onClose();
  }, [onClose, registerDirtyGuard]);

  const requestClose = useCallback(() => {
    if (dirty) {
      setConfirmCloseOpen(true);
      return;
    }
    wipeAndClose();
  }, [dirty, wipeAndClose]);

  useEffect(() => {
    if (!open) return;
    setStep(initialStep);
    setDraft(mode === 'edit' && editingDetail ? createDraftFromDetail(editingDetail) : createEmptyWizardDraft(availableNodes, availableMembers));
    setEditBase(editingDetail);
    setDirty(false); setConfirmCloseOpen(false); setValidationErrors([]); setSubmitError(null); setStaleReloadNotice(null);
  }, [open, mode, initialStep, editingDetail?.project_id]);

  useEffect(() => {
    if (!open || !dirty) { registerDirtyGuard(null); return; }
    registerDirtyGuard({
      isDirty: true,
      label: mode === 'create' ? '新建业务项目向导' : `编辑项目 ${draft.project_id}`,
      hideSaveAction: true,
      onSaveAndLeave: async () => false,
      onDiscard: () => { setDraft((prev) => wipeDraftTokens(prev)); setDirty(false); onClose(); },
    });
    return () => registerDirtyGuard(null);
  }, [open, dirty, mode, draft.project_id, registerDirtyGuard, onClose]);

  useEffect(() => () => setDraft((prev) => wipeDraftTokens(prev)), []);

  useEffect(() => {
    if (!open) return;
    prevFocusRef.current = document.activeElement as HTMLElement | null;
    const timer = window.setTimeout(() => { drawerRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE_SEL)?.[0]?.focus(); }, 0);
    const onKeyDown = (e: KeyboardEvent) => {
      if (confirmCloseOpen) return;
      if (e.key === 'Escape') { e.preventDefault(); requestClose(); return; }
      if (e.key === 'Tab' && drawerRef.current) {
        const list = Array.from(drawerRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SEL));
        if (list.length === 0) return;
        const first = list[0]!;
        const last = list[list.length - 1]!;
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => { window.clearTimeout(timer); window.removeEventListener('keydown', onKeyDown); prevFocusRef.current?.focus(); };
  }, [open, confirmCloseOpen, requestClose]);

  if (!open) return null;

  const updateDraft = (updater: (prev: WizardDraftState) => WizardDraftState) => {
    setDraft(updater);
    setDirty(true);
    setValidationErrors([]);
  };

  const handleNext = () => {
    const errs = step === 1 ? validateStep1(draft, allowedIntranetOrigins) : validateStep2(draft, mode);
    if (errs.length > 0) {
      setValidationErrors(errs);
      return;
    }
    setValidationErrors([]);
    setStep((s) => (s < 3 ? ((s + 1) as 1 | 2 | 3) : s));
  };

  const handleSubmit = async () => {
    const candidate = forSubmission(draft);
    const allErrs = [
      ...validateStep1(candidate, allowedIntranetOrigins),
      ...validateStep2(candidate, mode),
      ...validateStep3(candidate),
    ];
    if (!draft.change_reason.trim()) allErrs.push('请填写本次变更审计原因。');
    if (allErrs.length > 0) {
      setValidationErrors(allErrs);
      return;
    }
    setValidationErrors([]);
    setSubmitError(null);
    setStaleReloadNotice(null);
    try {
      let saved: AdminProjectDetail;
      if (mode === 'create') saved = await onCreate(buildCreateProjectPayload(candidate));
      else if (editBase) saved = await onUpdate(editBase.project_id, buildUpdateProjectPayload(candidate, editBase));
      else throw new ProjectEditError('未加载项目详情，无法保存。');
      setDraft((prev) => wipeDraftTokens(prev));
      setDirty(false);
      registerDirtyGuard(null);
      onSaved(saved);
    } catch (err) {
      if (err instanceof ApiError) {
        setSubmitError(err);
        if (err.isUnauthorized) setDraft((prev) => wipeDraftTokens(prev));
      } else {
        setValidationErrors([err instanceof ProjectEditError ? err.message : '提交失败，请检查网络连接后重试。']);
      }
    }
  };

  const handleReloadLatestOnConflict = async () => {
    if (!editBase || reloading) return;
    setReloading(true);
    try {
      const latest = await onReloadDetail(editBase.project_id);
      if (!latest) throw new ProjectEditError('无法加载最新配置，请重试。');
      setDraft(rebaseProjectDraft(createDraftFromDetail(editBase), draft, createDraftFromDetail(latest)));
      setEditBase(latest);
      setSubmitError(null);
      setValidationErrors([]);
      const caNotice = draft.ca_bundle_pem.trim() ? '重新提交会替换服务端 CA。' : '';
      setStaleReloadNotice(`已加载服务端最新配置 v${latest.config_version}，保留了您的修改。${caNotice}请核对后重新提交。`);
    } catch (err) {
      setValidationErrors([err instanceof ProjectEditError ? err.message : '无法加载最新配置，请重试。']);
    } finally {
      setReloading(false);
    }
  };

  const isStaleConflict = submitError?.code === 'STALE_PROJECT_CONFIG_VERSION';

  return (
    <>
      <div
        className="egolite-drawer-backdrop"
        role="presentation"
        data-testid="project-wizard-backdrop"
        onClick={(e) => {
          if (e.target === e.currentTarget) requestClose();
        }}
      >
        <aside
          ref={drawerRef}
          className="side-drawer onb-wizard-drawer"
          role="dialog"
          aria-modal="true"
          aria-labelledby="onb-wizard-title"
          data-testid="project-wizard-drawer"
        >
          <div className="onb-drawer-sticky-head stack-10">
            <div className="drawer-head" style={{ paddingBottom: 10 }}>
              <div className="stack-6">
                <h2 id="onb-wizard-title" className="section-title">
                  {mode === 'create'
                    ? '接入业务项目（三步可视化向导）'
                    : `编辑项目配置 · ${draft.project_id} (v${editBase?.config_version})`}
                </h2>
                <div className="onb-stepper" role="tablist" aria-label="向导步骤">
                  {([
                    [1, '1. 仓库与传输'],
                    [2, '2. 凭据与成员'],
                    [3, '3. R1 命令白名单'],
                  ] as const).map(([num, label]) => (
                    <button
                      key={num}
                      type="button"
                      role="tab"
                      aria-selected={step === num}
                      data-testid={`wizard-step-tab-${num}`}
                      className={`onb-step-pill ${step === num ? 'active' : ''}`}
                      onClick={() => {
                        if (mode === 'edit' || num < step) setStep(num);
                        else if (num === step + 1) handleNext();
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              <button type="button" className="btn btn-subtle btn-sm" data-testid="wizard-close-btn" onClick={requestClose}>
                关闭 (Esc)
              </button>
            </div>
          </div>

          <div className="onb-drawer-body stack-16">
            {draft.removedRepoKeys.length > 0 ? (
              <div className="ai-recovery-card is-warn" role="status">
                保存后将移除仓库 {draft.removedRepoKeys.join('、')} 及其托管凭据。
              </div>
            ) : null}
            {isStaleConflict ? (
              <div className="ai-recovery-card is-warn stack-8" role="alert" data-testid="wizard-stale-conflict-banner">
                <strong>
                  配置已被他人更新至 v{submitError.details?.current_config_version ?? '?'}，为避免覆盖最新结果已拦截本次保存（已保留您的草稿）
                </strong>
                <p className="ai-recovery-body">{submitError.guidance}</p>
                <div className="ai-recovery-actions">
                  <button type="button" className="btn btn-secondary btn-sm" data-testid="wizard-reload-latest-btn" disabled={reloading} onClick={() => void handleReloadLatestOnConflict()}>
                    加载服务端最新配置并对照
                  </button>
                </div>
              </div>
            ) : submitError ? (
              <div className="ai-recovery-card is-danger stack-6" role="alert" data-testid="wizard-submit-error">
                <strong>{submitError.code}：{submitError.userMessage}</strong>
                <p className="ai-recovery-body">{submitError.guidance}</p>
              </div>
            ) : null}

            {staleReloadNotice ? (
              <div className="ai-recovery-card is-accent" role="status" data-testid="wizard-stale-reloaded-notice">
                {staleReloadNotice}
              </div>
            ) : null}

            {validationErrors.length > 0 ? (
              <div className="ai-recovery-card is-danger stack-6" role="alert" data-testid="wizard-validation-errors">
                <strong>提交前请先修正以下 {validationErrors.length} 项校验问题：</strong>
                <ul className="onb-err-list">
                  {validationErrors.map((err, i) => <li key={i}>{err}</li>)}
                </ul>
              </div>
            ) : null}

            {reloading ? <p role="status">正在加载最新配置…</p> : step === 1 ? (
              <AdminProjectRepoStep
                mode={mode}
                draft={draft}
                allowedIntranetOrigins={allowedIntranetOrigins}
                availableNodes={availableNodes}
                onChange={updateDraft}
              />
            ) : null}

            {!reloading && step === 2 ? (
              <AdminProjectCredentialStep
                mode={mode}
                draft={draft}
                availableMembers={availableMembers}
                onChange={updateDraft}
                onRequestRotate={
                  mode === 'edit'
                    ? () => {
                        wipeAndClose();
                        onRequestRotate();
                      }
                    : undefined
                }
              />
            ) : null}

            {!reloading && step === 3 ? (
              <AdminProjectCommandStep
                mode={mode}
                draft={draft}
                connectionLocked={connectionLocked}
                onChange={updateDraft}
                onInspectRemote={(body) =>
                  onInspectRemote(mode, mode === 'edit' ? draft.project_id : null, body)
                }
              />
            ) : null}
          </div>

          <div className="onb-drawer-sticky-foot">
            <span className="onb-hint">零 DB 明文 · 默认 SIMULATION 零远端写入</span>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {step > 1 ? (
                <button type="button" className="btn btn-secondary btn-sm" data-testid="wizard-prev-btn" disabled={busy} onClick={() => setStep((s) => (s > 1 ? ((s - 1) as 1 | 2 | 3) : s))}>
                  上一步
                </button>
              ) : null}
              {step < 3 ? (
                <button type="button" className="btn btn-primary btn-sm" data-testid="wizard-next-btn" disabled={busy} onClick={handleNext}>
                  下一步
                </button>
              ) : (
                <button type="button" className="btn btn-primary btn-sm" data-testid="wizard-submit-btn" disabled={busy || connectionLocked || isStaleConflict} onClick={() => void handleSubmit()}>
                  {busy ? '正在原子保存...' : mode === 'create' ? '保存项目并进入只读核验' : '保存配置更改'}
                </button>
              )}
            </div>
          </div>
        </aside>
      </div>

      <UnsavedLeaveDialog
        open={confirmCloseOpen}
        label={mode === 'create' ? '新建业务项目向导' : `编辑项目 ${draft.project_id}`}
        hideSaveAction
        onSaveAndLeave={async () => undefined}
        onDiscardAndLeave={wipeAndClose}
        onCancel={() => setConfirmCloseOpen(false)}
      />
    </>
  );
}

export default AdminProjectWizardDrawer;
