import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../api/errors';
import {
  normalizeBrowserProfilePolicy,
  normalizeBrowserRunnerMode,
  type BrowserProfilePolicy,
  type BrowserRunnerMode,
} from '../api/executionNodeTypes';
import type {
  AcceptanceCriterionDraft,
  CreateTaskDraftRequest,
  DuplicateSourceMatch,
  ExternalSourceInput,
  UpdateTaskDraftRequest,
} from '../api/writeTypes';
import { useWorkspace } from '../state/workspaceStore';

const EMPTY_SOURCE: ExternalSourceInput = { system: 'JIRA', space: 'PROJ', kind: 'STORY', external_id: '' };

export function useTaskComposerForm() {
  const {
    authSession, health, projects = [], selectedProjectId, selectProject, projectReadiness,
    editingDraftTaskId, taskDetail, isConnectionLocked, apiClient, writeActions, openTask,
    setActiveView, registerDirtyGuard,
  } = useWorkspace();

  const isResumingExisting = Boolean(
    editingDraftTaskId && taskDetail && taskDetail.task.id === editingDraftTaskId,
  );
  const existingRev = isResumingExisting ? taskDetail!.revision : null;

  const [savedTaskId, setSavedTaskId] = useState<string | null>(editingDraftTaskId);
  const savedTaskIdRef = useRef<string | null>(editingDraftTaskId);
  savedTaskIdRef.current = savedTaskId;
  const inflightSaveRef = useRef<Promise<{ taskId: string; version: number } | null> | null>(null);
  const [stateVersion, setStateVersion] = useState<number>(
    isResumingExisting ? taskDetail!.task.state_version : 1,
  );
  const stateVersionRef = useRef<number>(stateVersion);
  stateVersionRef.current = stateVersion;
  const resolvedDefaultProjectId =
    (isResumingExisting ? taskDetail!.task.project_id : null) ??
    selectedProjectId ??
    projectReadiness?.project_id ??
    projects[0]?.project_id ??
    health?.default_project_id ??
    'mall-core';
  const [projectId, setProjectId] = useState(resolvedDefaultProjectId);
  const projectExplicitRef = useRef(false);
  const [title, setTitle] = useState(isResumingExisting ? taskDetail!.task.title : '');
  const [taskType, setTaskType] = useState(existingRev?.task_type ?? 'FEATURE');
  const [deliveryMode, setDeliveryMode] = useState<'SIMULATION' | 'REAL'>(
    existingRev?.delivery_mode === 'REAL' ? 'REAL' : 'SIMULATION',
  );
  const initialSavedRunner: BrowserRunnerMode | null = existingRev?.browser_runner
    ? normalizeBrowserRunnerMode(existingRev.browser_runner)
    : null;
  const defaultBrowserRunner = normalizeBrowserRunnerMode(
    projectReadiness?.default_browser_runner ?? health?.default_browser_runner ?? 'playwright_chromium',
  );
  const [browserRunner, setBrowserRunnerState] = useState<BrowserRunnerMode>(
    () => initialSavedRunner ?? defaultBrowserRunner,
  );
  const [browserRunnerExplicit, setBrowserRunnerExplicit] = useState(false);
  const persistedRunnerRef = useRef<BrowserRunnerMode | null>(initialSavedRunner);
  const setBrowserRunner = useCallback((next: BrowserRunnerMode) => {
    setBrowserRunnerState(next);
    setBrowserRunnerExplicit(true);
  }, []);
  const [browserProfilePolicy, setBrowserProfilePolicy] = useState<BrowserProfilePolicy>(() =>
    existingRev?.browser_profile_policy
      ? normalizeBrowserProfilePolicy(existingRev.browser_profile_policy)
      : 'ISOLATED_EPHEMERAL',
  );
  const [goal, setGoal] = useState(existingRev?.goal ?? '');
  const [criteria, setCriteria] = useState<AcceptanceCriterionDraft[]>(() => {
    if (existingRev?.acceptance_criteria.length) {
      return existingRev.acceptance_criteria.map((c) => ({
        id: c.id,
        title: c.title,
        expected: c.expected ?? c.evidence ?? '可自动复测验证通过',
      }));
    }
    return [{ id: 'A1', title: '', expected: '' }];
  });

  const [primarySource, setPrimarySource] = useState<ExternalSourceInput>(() =>
    existingRev?.primary_source ? existingRev.primary_source : { ...EMPTY_SOURCE },
  );
  const [extraSources, setExtraSources] = useState<ExternalSourceInput[]>(
    existingRev?.extra_sources ? existingRev.extra_sources : [],
  );
  const [duplicateMatches, setDuplicateMatches] = useState<DuplicateSourceMatch[]>([]);
  const [confirmSplit, setConfirmSplit] = useState(false);
  const [splitReason, setSplitReason] = useState(existingRev?.split_reason ?? '');

  const [isDirty, setIsDirty] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [missingItems, setMissingItems] = useState<string[]>(
    isResumingExisting ? taskDetail!.missing_admission_items ?? [] : [],
  );
  const [softBudgetError, setSoftBudgetError] = useState<ApiError | null>(null);
  const [formError, setFormError] = useState<ApiError | null>(null);
  const [savedReceipt, setSavedReceipt] = useState<string | null>(
    editingDraftTaskId ? `草稿已加载（${editingDraftTaskId}）` : null,
  );
  const [admissionReadyToResume, setAdmissionReadyToResume] = useState(false);

  const mn01Demo = health?.mn01_demo_direct === true;
  useEffect(() => {
    if (isResumingExisting || projectExplicitRef.current || mn01Demo || isDirty) return;
    const nextProject = selectedProjectId || projectReadiness?.project_id || projects[0]?.project_id;
    if (nextProject && nextProject !== projectId) setProjectId(nextProject);
  }, [isResumingExisting, isDirty, mn01Demo, projectId, projectReadiness?.project_id, projects, selectedProjectId]);

  const handleChangeProject = useCallback(
    (nextId: string) => {
      projectExplicitRef.current = true;
      setProjectId(nextId);
      setIsDirty(true);
      setSavedReceipt(null);
      if (typeof selectProject === 'function') void selectProject(nextId);
    },
    [selectProject],
  );

  useEffect(() => {
    if (!mn01Demo || savedTaskId || isDirty) return;
    setProjectId('mall-core');
    setTitle('双仓合成验证');
    setGoal('仅将 order-api 和 shop-web 的 pending 改为 paid');
    setCriteria([{ id: 'A1', title: '双仓状态一致', expected: 'paid' }]);
    setDeliveryMode('SIMULATION');
  }, [mn01Demo, savedTaskId, isDirty]);

  const markDirty = () => {
    setIsDirty(true);
    setSavedReceipt(null);
  };

  const syncServerVersionAfterBlocked = useCallback(
    async (taskId: string) => {
      try {
        const latest = await apiClient.getTaskDetail(taskId);
        setStateVersion(latest.task.state_version);
        if (latest.missing_admission_items) setMissingItems(latest.missing_admission_items);
      } catch {
        // 忽略同步异常，由冲突刷新兜底
      }
    },
    [apiClient],
  );

  const buildBrowserFields = useCallback((): Pick<
    UpdateTaskDraftRequest,
    'browser_runner' | 'browser_profile_policy'
  > => {
    if (browserRunner === 'ego_lite') {
      return { browser_runner: 'ego_lite', browser_profile_policy: browserProfilePolicy };
    }
    const mustSend =
      browserRunner !== 'playwright_chromium' ||
      browserRunnerExplicit ||
      initialSavedRunner === 'ego_lite' ||
      persistedRunnerRef.current === 'ego_lite' ||
      defaultBrowserRunner !== 'playwright_chromium';
    return mustSend ? { browser_runner: browserRunner, browser_profile_policy: null } : {};
  }, [browserProfilePolicy, browserRunner, browserRunnerExplicit, defaultBrowserRunner, initialSavedRunner]);

  const buildDraftFields = useCallback(() => {
    const cleanSource = (s: ExternalSourceInput): ExternalSourceInput => ({
      system: s.system.trim() || 'JIRA',
      space: s.space.trim() || 'PROJ',
      kind: s.kind.trim() || 'STORY',
      external_id: s.external_id.trim(),
    });
    const cleanedPrimary = primarySource.external_id.trim() ? cleanSource(primarySource) : undefined;
    const cleanedExtras = extraSources.filter((s) => s.external_id.trim()).map(cleanSource);
    const cleanedCriteria = criteria
      .filter((c) => c.title.trim() && c.expected.trim())
      .map((c, idx) => ({ id: `A${idx + 1}`, title: c.title.trim(), expected: c.expected.trim() }));
    const splitFrom = confirmSplit && duplicateMatches[0] ? duplicateMatches[0].task_id : undefined;
    const splitReasonClean = confirmSplit && splitReason.trim() ? splitReason.trim() : undefined;
    return { cleanedPrimary, cleanedExtras, cleanedCriteria, splitFrom, splitReasonClean, browserFields: buildBrowserFields() };
  }, [buildBrowserFields, confirmSplit, criteria, duplicateMatches, extraSources, primarySource, splitReason]);

  const handleSaveDraft = useCallback(async (): Promise<{ taskId: string; version: number } | null> => {
    if (inflightSaveRef.current) return inflightSaveRef.current;
    setFormError(null);
    setFieldErrors({});
    if (!title.trim()) {
      setFieldErrors({ title: '保存草稿前请填写任务标题（至少 1 个字符）。' });
      return null;
    }
    const fields = buildDraftFields();
    const run = (async (): Promise<{ taskId: string; version: number } | null> => {
      try {
        const existingId = savedTaskIdRef.current;
        if (!existingId) {
          const body: CreateTaskDraftRequest = {
            project_id: projectId,
            title: title.trim(),
            goal: goal.trim(),
            task_type: taskType || undefined,
            acceptance_criteria: fields.cleanedCriteria,
            primary_source: fields.cleanedPrimary ?? null,
            extra_sources: fields.cleanedExtras,
            split_from_task_id: fields.splitFrom ?? null,
            split_reason: fields.splitReasonClean ?? null,
            ...fields.browserFields,
          };
          const res = await writeActions.createTaskDraft(body);
          savedTaskIdRef.current = res.task_id;
          stateVersionRef.current = res.state_version;
          persistedRunnerRef.current = browserRunner;
          setSavedTaskId(res.task_id);
          setStateVersion(res.state_version);
          setMissingItems(res.missing_admission_items ?? []);
          setSavedReceipt(`草稿已保存（${res.task_id} · 状态版本 v${res.state_version}）`);
          setIsDirty(false);
          return { taskId: res.task_id, version: res.state_version };
        }
        const patchBody: UpdateTaskDraftRequest = {
          expected_state_version: stateVersionRef.current,
          title: title.trim(),
          goal: goal.trim() || undefined,
          task_type: taskType || undefined,
          acceptance_criteria: fields.cleanedCriteria,
          primary_source: fields.cleanedPrimary ?? null,
          extra_sources: fields.cleanedExtras,
          split_from_task_id: fields.splitFrom ?? null,
          split_reason: fields.splitReasonClean ?? null,
          ...fields.browserFields,
        };
        const res = await writeActions.updateTaskDraft(existingId, patchBody);
        stateVersionRef.current = res.state_version;
        persistedRunnerRef.current = browserRunner;
        setStateVersion(res.state_version);
        setMissingItems(res.missing_admission_items ?? []);
        setSavedReceipt(`草稿已保存（${res.task_id} · 状态版本 v${res.state_version}）`);
        setIsDirty(false);
        return { taskId: res.task_id, version: res.state_version };
      } catch (err) {
        if (err instanceof ApiError) {
          setFormError(err);
          if (err.details?.field_errors) setFieldErrors(err.details.field_errors);
          if (err.details?.missing_items) setMissingItems(err.details.missing_items);
        }
        return null;
      } finally {
        inflightSaveRef.current = null;
      }
    })();
    inflightSaveRef.current = run;
    return run;
  }, [browserRunner, buildDraftFields, goal, projectId, taskType, title, writeActions]);

  useEffect(() => {
    registerDirtyGuard({
      isDirty,
      label: savedTaskId ? `任务草稿 ${savedTaskId}` : '新建研发任务草稿',
      onSaveAndLeave: async () => Boolean(await handleSaveDraft()),
    });
    return () => registerDirtyGuard(null);
  }, [handleSaveDraft, isDirty, registerDirtyGuard, savedTaskId]);

  useEffect(() => {
    if (!isDirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [isDirty]);

  const handleCheckDuplicates = async () => {
    if (!primarySource.external_id.trim()) { setDuplicateMatches([]); return; }
    try {
      let targetId = savedTaskId;
      if (!targetId && title.trim()) targetId = (await handleSaveDraft())?.taskId ?? null;
      const matches = await writeActions.checkDuplicateSources(targetId ?? 'draft', {
        system: primarySource.system.trim() || 'JIRA',
        space: primarySource.space.trim() || 'PROJ',
        kind: primarySource.kind.trim() || 'STORY',
        external_id: primarySource.external_id.trim(),
      });
      setDuplicateMatches(matches);
    } catch { /* 忽略只读后端探测异常 */ }
  };

  const handleSubmitInitial = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    setSoftBudgetError(null);
    setFieldErrors({});
    setAdmissionReadyToResume(false);

    const nextErrors: Record<string, string> = {};
    if (!title.trim()) nextErrors.title = '请填写任务标题';
    if (!goal.trim()) nextErrors.goal = '请填写清晰的目标边界';
    const validAc = criteria.filter((c) => c.title.trim() && c.expected.trim());
    if (validAc.length === 0) {
      nextErrors.acceptance_criteria = '进入规划前至少需要 1 条完整的验收条件（标题与预期结果）';
    }
    if (duplicateMatches.length > 0 && (!confirmSplit || !splitReason.trim())) {
      nextErrors.split_reason = '检测到同源关联任务，请勾选确认有意拆分并填写拆分原因';
    }
    if (Object.keys(nextErrors).length > 0) {
      setFieldErrors(nextErrors);
      setMissingItems(Object.values(nextErrors));
      return;
    }

    let targetTaskId = savedTaskId;
    let targetVersion = stateVersion;
    if (!targetTaskId || isDirty) {
      const saved = await handleSaveDraft();
      if (!saved) return;
      targetTaskId = saved.taskId;
      targetVersion = saved.version;
    }

    try {
      const browserFields = buildBrowserFields();
      const res = await writeActions.submitRevision(targetTaskId, {
        expected_state_version: targetVersion,
        mode: 'SUBMIT_INITIAL',
        goal: goal.trim(),
        acceptance_criteria: validAc.map((c, idx) => ({
          id: `A${idx + 1}`,
          title: c.title.trim(),
          expected: c.expected.trim(),
        })),
        delivery_mode: deliveryMode,
        ...browserFields,
      });
      setStateVersion(res.state_version);
      setMissingItems([]);
      setIsDirty(false);
      registerDirtyGuard(null);
      openTask(targetTaskId, 'plan', { preserveNotice: true });
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 428 || err.code === 'SOFT_BUDGET_APPROVAL_REQUIRED') {
          setSoftBudgetError(err);
          setAdmissionReadyToResume(true);
          await syncServerVersionAfterBlocked(targetTaskId);
          return;
        }
        setFormError(err);
        if (err.details?.missing_items) setMissingItems(err.details.missing_items);
        if (err.details?.field_errors) setFieldErrors(err.details.field_errors);
        if (err.code === 'ADMISSION_BLOCKED') {
          setAdmissionReadyToResume(true);
          await syncServerVersionAfterBlocked(targetTaskId);
        }
      }
    }
  };

  const handleResumeAdmission = async () => {
      if (!savedTaskId) return;
    setFormError(null); setSoftBudgetError(null);
    try {
      const res = await writeActions.resumeAdmission(savedTaskId, stateVersion);
      setStateVersion(res.state_version); setMissingItems([]); setIsDirty(false); registerDirtyGuard(null);
      openTask(savedTaskId, 'plan', { preserveNotice: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setFormError(err);
        if (err.details?.missing_items) setMissingItems(err.details.missing_items);
        if (err.code === 'ADMISSION_BLOCKED' || err.isVersionConflict) await syncServerVersionAfterBlocked(savedTaskId);
      }
    }
  };

  return {
    mn01Demo, actor: authSession.actor, projects, projectReadiness, isConnectionLocked,
    writeBusy: writeActions.writeBusy, savedTaskId, stateVersion, setStateVersion,
    projectId, setProjectId, handleChangeProject, title, setTitle, taskType, setTaskType,
    deliveryMode, setDeliveryMode, browserRunner, setBrowserRunner,
    browserProfilePolicy, setBrowserProfilePolicy, goal, setGoal,
    criteria, setCriteria, primarySource, setPrimarySource, extraSources, setExtraSources,
    duplicateMatches, confirmSplit, setConfirmSplit, splitReason, setSplitReason,
    isDirty, fieldErrors, missingItems, softBudgetError, formError, setFormError,
    savedReceipt, admissionReadyToResume, markDirty, handleSaveDraft, handleCheckDuplicates,
    handleSubmitInitial, handleResumeAdmission, openTask, setActiveView,
  };
}
