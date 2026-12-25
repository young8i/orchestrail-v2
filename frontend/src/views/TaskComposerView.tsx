import { AcceptanceCriteriaDraftEditor } from '../components/AcceptanceCriteriaDraftEditor';
import { AdmissionPreviewCard } from '../components/AdmissionPreviewCard';
import { ExternalSourceSection } from '../components/ExternalSourceSection';
import { GuardBanner } from '../components/GuardBanner';
import { TaskBasicFieldsSection } from '../components/TaskBasicFieldsSection';
import { useTaskComposerForm } from './useTaskComposerForm';

export function TaskComposerView() {
  const form = useTaskComposerForm();
  const writeDisabled = form.isConnectionLocked || form.writeBusy;
  const hasDuplicateUnconfirmed =
    form.duplicateMatches.length > 0 && (!form.confirmSplit || !form.splitReason.trim());

  return (
    <div className="stack-24" data-testid="view-task-composer">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">
            {form.savedTaskId ? `编辑任务草稿 · ${form.savedTaskId}` : '新建研发任务与准入草稿'}
          </h1>
          <div className="page-meta">
            <span>
              负责人 · <strong>{form.actor?.name ?? '本人'}</strong>（本人自动负责，不可转派）
            </span>
            {form.savedTaskId ? <span className="code-chip">v{form.stateVersion}</span> : null}
            {form.isDirty ? <span className="badge badge-warn">有未保存修改</span> : null}
          </div>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => form.setActiveView('workbench')}
        >
          返回工作台
        </button>
      </div>

      {form.savedReceipt ? (
        <GuardBanner
          variant="readonly"
          title={form.savedReceipt}
          description="草稿已入库保留稳定单号；补齐验收条件并通过准入检查后，点击「提交并进入只读规划」。"
          testId="draft-saved-banner"
        />
      ) : null}

      {form.softBudgetError ? (
        <GuardBanner
          variant="partial"
          code={form.softBudgetError.code}
          title={form.softBudgetError.userMessage}
          description={`${form.softBudgetError.guidance} 获批单次软额度后，请点击下方「确认条件已就绪，进入规划」显式继续。`}
          testId="composer-soft-budget-banner"
        />
      ) : null}

      {form.formError ? (
        <GuardBanner
          variant={form.formError.isReadOnlyBlocked ? 'readonly' : 'error'}
          code={`${form.formError.status || 'NET'} · ${form.formError.code}`}
          title={form.formError.userMessage}
          description={
            form.formError.isVersionConflict
              ? `服务端最新状态版本为 v${form.formError.details?.current_state_version ?? '?'}。您的表单内容已完整保留，请刷新同步后提交。`
              : form.formError.guidance
          }
          action={
            form.formError.isVersionConflict ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                data-testid="composer-conflict-refresh-btn"
                onClick={() => {
                  const nextVer = form.formError?.details?.current_state_version;
                  if (typeof nextVer === 'number') form.setStateVersion(nextVer);
                  form.setFormError(null);
                }}
              >
                刷新最新版本号
              </button>
            ) : undefined
          }
          testId="composer-error-banner"
        />
      ) : null}

      <div className="composer-grid">
        <form className="stack-24" onSubmit={(e) => void form.handleSubmitInitial(e)} noValidate>
          <TaskBasicFieldsSection
            projectId={form.projectId}
            taskType={form.taskType}
            title={form.title}
            goal={form.goal}
            deliveryMode={form.deliveryMode}
            titleError={form.fieldErrors.title}
            goalError={form.fieldErrors.goal}
            onChangeProject={(v) => {
              form.setProjectId(v);
              form.markDirty();
            }}
            onChangeTaskType={(v) => {
              form.setTaskType(v);
              form.markDirty();
            }}
            onChangeTitle={(v) => {
              form.setTitle(v);
              form.markDirty();
            }}
            onChangeGoal={(v) => {
              form.setGoal(v);
              form.markDirty();
            }}
            onChangeDeliveryMode={(v) => {
              form.setDeliveryMode(v);
              form.markDirty();
            }}
          />

          <AcceptanceCriteriaDraftEditor
            criteria={form.criteria}
            errorMessage={form.fieldErrors.acceptance_criteria}
            onChange={(next) => {
              form.setCriteria(next);
              form.markDirty();
            }}
          />

          <ExternalSourceSection
            primarySource={form.primarySource}
            extraSources={form.extraSources}
            duplicateMatches={form.duplicateMatches}
            confirmSplit={form.confirmSplit}
            splitReason={form.splitReason}
            splitReasonError={form.fieldErrors.split_reason}
            connectionLocked={form.isConnectionLocked}
            onChangePrimary={(next) => {
              form.setPrimarySource(next);
              form.markDirty();
            }}
            onChangeExtras={(next) => {
              form.setExtraSources(next);
              form.markDirty();
            }}
            onCheckDuplicates={form.handleCheckDuplicates}
            onChangeConfirmSplit={form.setConfirmSplit}
            onChangeSplitReason={form.setSplitReason}
            onOpenRelatedTask={(id) => form.openTask(id)}
          />

          <div className="composer-actions">
            <button
              type="button"
              className="btn btn-secondary"
              disabled={writeDisabled}
              data-testid="save-draft-btn"
              onClick={() => void form.handleSaveDraft()}
            >
              {form.writeBusy ? '保存中...' : '保存草稿'}
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={writeDisabled}
              data-testid="submit-initial-revision-btn"
            >
              {form.writeBusy ? '正在提交准入...' : '提交并进入只读规划'}
            </button>
            {form.admissionReadyToResume && form.savedTaskId ? (
              <button
                type="button"
                className="btn btn-primary"
                disabled={writeDisabled}
                data-testid="composer-resume-admission-btn"
                onClick={() => void form.handleResumeAdmission()}
              >
                确认条件已就绪，进入规划
              </button>
            ) : null}
          </div>
        </form>

        <AdmissionPreviewCard
          projectReadiness={form.projectReadiness}
          title={form.title}
          goal={form.goal}
          criteria={form.criteria}
          deliveryMode={form.deliveryMode}
          serverMissingItems={form.missingItems}
          hasDuplicateUnconfirmed={hasDuplicateUnconfirmed}
        />
      </div>
    </div>
  );
}
