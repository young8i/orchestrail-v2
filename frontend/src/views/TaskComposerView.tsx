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
        <form id="task-composer-form" className="composer-sheet" onSubmit={(e) => void form.handleSubmitInitial(e)} noValidate>
          {form.mn01Demo ? (
            <section className="flat-section stack-12" data-testid="mn01-demo-template">
              <h2 className="section-title">{form.title}</h2>
              <p>mn01 试点直调 Engineer CLI 模式，未启用沙箱/出站代理隔离，仅限演示双仓模拟交付。</p>
              <p>本次使用合成数据。提交后由本人确认方案和用例，再分别授权两个演示仓库。</p>
              <strong>{form.goal}</strong>
              <p>验收条件 A1 · 双仓状态一致，预期均为 paid。</p>
            </section>
          ) : (
            <>
              <TaskBasicFieldsSection
                projectId={form.projectId}
                projects={form.projects}
                projectReadiness={form.projectReadiness}
                taskType={form.taskType}
                title={form.title}
                goal={form.goal}
                deliveryMode={form.deliveryMode}
                browserRunner={form.browserRunner}
                browserProfilePolicy={form.browserProfilePolicy}
                allowedBrowserRunners={form.projectReadiness?.allowed_browser_runners}
                realDeliveryAllowed={form.projectReadiness?.real_delivery_allowed}
                titleError={form.fieldErrors.title}
                goalError={form.fieldErrors.goal}
                onChangeProject={form.handleChangeProject}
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
                onChangeBrowserRunner={(v) => {
                  form.setBrowserRunner(v);
                  form.markDirty();
                }}
                onChangeBrowserProfilePolicy={(v) => {
                  form.setBrowserProfilePolicy(v);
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
            </>
          )}
        </form>

        <AdmissionPreviewCard
          projectReadiness={form.projectReadiness}
          title={form.title}
          goal={form.goal}
          criteria={form.criteria}
          deliveryMode={form.deliveryMode}
          serverMissingItems={form.missingItems}
          hasDuplicateUnconfirmed={hasDuplicateUnconfirmed}
          formId="task-composer-form"
          writeDisabled={writeDisabled}
          writeBusy={form.writeBusy}
          canResumeAdmission={Boolean(form.admissionReadyToResume && form.savedTaskId)}
          onSaveDraft={() => void form.handleSaveDraft()}
          onResumeAdmission={() => void form.handleResumeAdmission()}
        />
      </div>
    </div>
  );
}
