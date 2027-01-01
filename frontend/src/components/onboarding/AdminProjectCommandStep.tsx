import { useState } from 'react';
import type { CommandSlot } from '../../api/genericRepoTypes';
import type { RemoteInspectRequest, RemoteInspectResponse } from '../../api/projectOnboardingTypes';
import type { PreviewMode } from '../../api/types';
import { AdminProjectRemoteInspectBox } from './AdminProjectRemoteInspectBox';
import { visibleStep } from './onboardingEdits';
import {
  APPROVED_R1_TOOLS,
  COMMAND_SLOT_LIMITS,
  type WizardCommandStepDraft,
  type WizardDraftState,
} from './onboardingHelpers';
import { validateCommandArg } from './onboardingValidators';

export interface AdminProjectCommandStepProps {
  mode: 'create' | 'edit';
  draft: WizardDraftState;
  connectionLocked: boolean;
  onChange: (updater: (prev: WizardDraftState) => WizardDraftState) => void;
  onInspectRemote: (body: RemoteInspectRequest) => Promise<RemoteInspectResponse>;
}

const OPTIONAL_SLOTS: CommandSlot[] = ['install', 'lint'];

export function AdminProjectCommandStep({
  mode,
  draft,
  connectionLocked,
  onChange,
  onInspectRemote,
}: AdminProjectCommandStepProps) {
  const [inspectRepoKey, setInspectRepoKey] = useState<string>(draft.repos[0]?.repo_key ?? '');
  const [argInputs, setArgInputs] = useState<Record<number, string>>({});

  const activeRepoKey = draft.repos.some((r) => r.repo_key === inspectRepoKey)
    ? inspectRepoKey
    : draft.repos[0]?.repo_key ?? '';

  const setPreviewMode = (nextMode: PreviewMode) => {
    onChange((prev) => {
      let nextSteps = prev.steps;
      const firstRepo = prev.repos.find((r) => r.repo_role === 'MODIFIABLE')?.repo_key;
      if (!firstRepo) return prev;
      if (nextMode === 'MANAGED_PREVIEW') {
        const next = { ...prev, preview_mode: nextMode };
        if (!nextSteps.some((s) => s.slot === 'preview_start' && visibleStep(next, s))) {
          nextSteps = [
            ...nextSteps,
            { repo_key: firstRepo, slot: 'preview_start', tool: 'npm', args: ['run', 'preview'], cwd: '.', timeout_seconds: '60', reviewed_files: [{ path: 'package.json', sha256: '' }] },
          ];
        }
        if (!nextSteps.some((s) => s.slot === 'preview_healthcheck' && visibleStep(next, s))) {
          nextSteps = [
            ...nextSteps,
            { repo_key: firstRepo, slot: 'preview_healthcheck', tool: 'node', args: ['healthcheck.js'], cwd: '.', timeout_seconds: '30', reviewed_files: [{ path: 'healthcheck.js', sha256: '' }] },
          ];
        }
      }
      return { ...prev, preview_mode: nextMode, steps: nextSteps };
    });
  };

  const applyBranch = (branchName: string) => {
    onChange((prev) => ({
      ...prev,
      repos: prev.repos.map((r) => (r.repo_key === activeRepoKey ? { ...r, target_branch: branchName } : r)),
    }));
  };

  const applyDigest = (filePath: string, sha256: string) => {
    onChange((prev) => ({
      ...prev,
      steps: prev.steps.map((s) => {
        if (s.repo_key !== activeRepoKey) return s;
        const exists = s.reviewed_files.some((rf) => rf.path === filePath);
        const nextFiles = exists
          ? s.reviewed_files.map((rf) => (rf.path === filePath ? { path: filePath, sha256 } : rf))
          : [...s.reviewed_files.filter((rf) => rf.path.trim() || rf.sha256.trim()), { path: filePath, sha256 }];
        return { ...s, reviewed_files: nextFiles };
      }),
    }));
  };

  const updateStep = (idx: number, patch: Partial<WizardCommandStepDraft>) => {
    onChange((prev) => ({ ...prev, steps: prev.steps.map((s, i) => (i === idx ? { ...s, ...patch } : s)) }));
  };

  const addArg = (idx: number) => {
    const raw = (argInputs[idx] ?? '').trim();
    if (!raw) return;
    const tokens = raw.split(/\s+/).filter(Boolean);
    onChange((prev) => ({
      ...prev,
      steps: prev.steps.map((s, i) => (i === idx ? { ...s, args: [...s.args, ...tokens] } : s)),
    }));
    setArgInputs((prev) => ({ ...prev, [idx]: '' }));
  };

  const removeArg = (stepIdx: number, argIdx: number) => {
    onChange((prev) => ({
      ...prev,
      steps: prev.steps.map((s, i) => (i === stepIdx ? { ...s, args: s.args.filter((_, j) => j !== argIdx) } : s)),
    }));
  };

  const addOptionalSlot = (repoKey: string, slot: CommandSlot) => {
    onChange((prev) => {
      if (prev.steps.some((s) => s.repo_key === repoKey && s.slot === slot)) return prev;
      return {
        ...prev,
        steps: [
          ...prev.steps,
          {
            repo_key: repoKey,
            slot,
            tool: 'npm',
            args: slot === 'install' ? ['ci', '--ignore-scripts'] : ['run', 'lint'],
            cwd: '.',
            timeout_seconds: String(COMMAND_SLOT_LIMITS[slot] ?? 120),
            reviewed_files: [{ path: 'package.json', sha256: '' }],
          },
        ],
      };
    });
  };

  return (
    <div className="stack-16" data-testid="wizard-step-3">
      <div className="onb-card stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">1. 预览模式与命令配置版本</h3>
          <span className="code-chip mono">shell=False · 16 项受审工具白名单</span>
        </div>

        <div className="onb-grid-2">
          <label className="field">
            <span className="field-label">预览模式 *</span>
            <select
              className="select"
              data-testid="wizard-preview-mode-select"
              value={draft.preview_mode}
              onChange={(e) => setPreviewMode(e.target.value as PreviewMode)}
            >
              <option value="HEADLESS_CHECKS_ONLY">HEADLESS_CHECKS_ONLY（无预览 · 仅构建与单测，推荐）</option>
              <option value="MANAGED_PREVIEW">MANAGED_PREVIEW（受控预览 · 需配置 preview 槽位）</option>
            </select>
          </label>

          <label className="field">
            <span className="field-label">命令白名单版本（profile_version）*</span>
            <input
              type="text"
              className="input mono"
              data-testid="wizard-profile-version-input"
              value={draft.profile_version}
              onChange={(e) => onChange((p) => ({ ...p, profile_version: e.target.value }))}
            />
          </label>
        </div>
      </div>

      <AdminProjectRemoteInspectBox
        key={activeRepoKey}
        mode={mode}
        draft={draft}
        activeRepoKey={activeRepoKey}
        connectionLocked={connectionLocked}
        onSelectRepoKey={setInspectRepoKey}
        onInspectRemote={onInspectRemote}
        onApplyBranch={applyBranch}
        onApplyDigest={applyDigest}
      />

      <div className="onb-card stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">3. R1 受控命令白名单槽位（build / unit_test 必选）</h3>
          <div className="onb-chip-row">
            {OPTIONAL_SLOTS.map((slot) => (
              <button
                key={slot}
                type="button"
                className="btn btn-subtle btn-sm"
                data-testid={`add-slot-${slot}-btn`}
                disabled={!draft.repos.some((r) => r.repo_key === activeRepoKey && r.repo_role === 'MODIFIABLE')}
                onClick={() => addOptionalSlot(activeRepoKey, slot)}
              >
                + {slot}
              </button>
            ))}
          </div>
        </div>

        <div className="stack-12">
          {draft.steps.map((step, idx) => {
            if (!visibleStep(draft, step)) return null;
            const isRequired = step.slot === 'build' || step.slot === 'unit_test';
            const maxSec = COMMAND_SLOT_LIMITS[step.slot] ?? 300;
            const badArg = step.args.map((a) => validateCommandArg(a)).find(Boolean);
            return (
              <div key={`${step.repo_key}-${step.slot}-${idx}`} className="onb-subcard stack-10" data-testid={`cmd-step-card-${step.slot}-${idx}`}>
                <div className="section-bar" style={{ marginBottom: 0 }}>
                  <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                    <span className={`badge ${isRequired ? 'badge-accent' : 'badge-neutral'} mono`}>
                      {step.slot}{isRequired ? ' · 必选' : ' · 可选'}
                    </span>
                    <span className="code-chip mono">{step.repo_key}</span>
                  </div>
                  {!isRequired ? (
                    <button
                      type="button"
                      className="btn btn-danger-outline btn-sm"
                      onClick={() => onChange((prev) => ({ ...prev, steps: prev.steps.filter((_, i) => i !== idx) }))}
                    >
                      移除槽位
                    </button>
                  ) : null}
                </div>

                <div className="onb-grid-3">
                  <label className="field">
                    <span className="field-label">受审工具（16 项白名单）*</span>
                    <select
                      className="select mono"
                      data-testid={`step-tool-select-${idx}`}
                      value={step.tool}
                      onChange={(e) => updateStep(idx, { tool: e.target.value })}
                    >
                      {APPROVED_R1_TOOLS.map((t) => (
                        <option key={t} value={t}>{t}</option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    <span className="field-label">相对工作目录（cwd）</span>
                    <input type="text" className="input mono" value={step.cwd} onChange={(e) => updateStep(idx, { cwd: e.target.value })} />
                  </label>
                  <label className="field">
                    <span className="field-label">超时秒数（上限 {maxSec}s）</span>
                    <input type="text" inputMode="numeric" className="input mono" placeholder={`默认 ${maxSec}s`} value={step.timeout_seconds} onChange={(e) => updateStep(idx, { timeout_seconds: e.target.value })} />
                  </label>
                </div>

                <div className="stack-6">
                  <span className="field-label">参数组（argv[1..]，禁止 shell 元字符）</span>
                  <div className="onb-chip-row">
                    {step.args.map((arg, aIdx) => (
                      <span key={`${arg}-${aIdx}`} className="onb-arg-chip mono">
                        {arg}
                        <button type="button" aria-label={`移除参数 ${arg}`} onClick={() => removeArg(idx, aIdx)}>×</button>
                      </span>
                    ))}
                  </div>
                  <div className="onb-secret-row">
                    <input
                      type="text"
                      className="input mono"
                      data-testid={`step-arg-input-${idx}`}
                      placeholder="输入参数后回车或点添加，例如 -B -DskipTests compile"
                      value={argInputs[idx] ?? ''}
                      onChange={(e) => setArgInputs((p) => ({ ...p, [idx]: e.target.value }))}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          addArg(idx);
                        }
                      }}
                    />
                    <button type="button" className="btn btn-secondary btn-sm" data-testid={`step-arg-add-btn-${idx}`} onClick={() => addArg(idx)}>
                      + 添加参数
                    </button>
                  </div>
                  {badArg ? <span className="onb-field-err" role="alert">{badArg}</span> : null}
                </div>

                <div className="onb-cmd-preview mono" data-testid={`step-preview-${idx}`}>
                  shell=False · {[step.tool, ...step.args].join(' ')}
                </div>

                <div className="stack-6">
                  <div className="section-bar" style={{ marginBottom: 0 }}>
                    <span className="field-label">受审文件（reviewed_files · 64 位小写 SHA-256）*</span>
                    <button
                      type="button"
                      className="btn btn-subtle btn-sm"
                      onClick={() => updateStep(idx, { reviewed_files: [...step.reviewed_files, { path: '', sha256: '' }] })}
                    >
                      + 添加受审文件
                    </button>
                  </div>
                  {step.reviewed_files.map((rf, rfIdx) => (
                    <div key={rfIdx} className="onb-rf-row">
                      <input
                        type="text"
                        className="input mono"
                        data-testid={`step-rf-path-${idx}-${rfIdx}`}
                        placeholder="pom.xml"
                        value={rf.path}
                        onChange={(e) =>
                          updateStep(idx, {
                            reviewed_files: step.reviewed_files.map((item, j) => (j === rfIdx ? { ...item, path: e.target.value } : item)),
                          })
                        }
                      />
                      <input
                        type="text"
                        className="input mono"
                        data-testid={`step-rf-sha-${idx}-${rfIdx}`}
                        placeholder="64 位小写十六进制 SHA-256（手工兜底或上方一键填入）"
                        value={rf.sha256}
                        onChange={(e) =>
                          updateStep(idx, {
                            reviewed_files: step.reviewed_files.map((item, j) =>
                              j === rfIdx ? { ...item, sha256: e.target.value.trim().toLowerCase() } : item,
                            ),
                          })
                        }
                      />
                      <button
                        type="button"
                        className="btn btn-subtle btn-sm"
                        onClick={() => updateStep(idx, { reviewed_files: step.reviewed_files.filter((_, j) => j !== rfIdx) })}
                      >
                        删除
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
