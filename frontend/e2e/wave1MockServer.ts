import type { Page, Route } from '@playwright/test';

export interface Wave1MockController {
  injectNextResolve409: () => void;
  injectNextSubmit422: (missingItems: string[]) => void;
  injectNextSubmit428: () => void;
  getIdempotencyKeys: () => string[];
  getLastResolveBody: () => Record<string, unknown> | null;
}

/**
 * 100% 对齐 ff1da0f:contracts/openapi.json 的 Wave 1 有状态契约 Mock 服务。
 */
export async function installWave1ContractMock(page: Page): Promise<Wave1MockController> {
  const seenKeys: string[] = [];
  let lastResolveBody: Record<string, unknown> | null = null;
  let failNextResolve409 = false;
  let failNextSubmit422: string[] | null = null;
  let failNextSubmit428 = false;

  let policyVersionNum = 4;
  let optionalSastEnabled = false;
  let nextTaskSeq = 2001;
  let activeHalts: Array<{
    scope_type: string;
    scope_id: string;
    reason: string;
    actor_id: string;
    updated_at: string;
  }> = [];

  interface MockTaskState {
    id: string;
    project_id: string;
    title: string;
    external_source: string;
    stage_label: string;
    state_version: number;
    todo_version: number;
    delivery_mode: 'SIMULATION' | 'REAL';
    review_required: boolean;
    missing_admission_items: string[];
    approved_plan_id: string | null;
    testing_started_at: string | null;
    revisions: Array<{
      id: string;
      revision_no: number;
      goal: string;
      pinned_policy_release_id: string;
      workflow_release_id: string | null;
      parent_revision_id: string | null;
      delivery_mode: 'SIMULATION' | 'REAL' | null;
      fix_rounds_used: number;
      fix_rounds_limit: number;
      acceptance_criteria: Array<{ id: string; title: string; expected: string; status?: string }>;
    }>;
    current_revision_id: string;
    next_revision_draft: {
      goal: string;
      acceptance_criteria: Array<{ id: string; title: string; expected: string }>;
      change_reason?: string | null;
    } | null;
    plan_versions: Array<{
      plan_version_id: string;
      plan_no: number;
      run_id: string;
      status: string;
      plan: string;
      reason: string | null;
      rejection_reason?: string | null;
      testcase_digest: string;
      confirmed_repos: string[];
      repo_baselines: Record<string, string>;
      changed_ids: string[];
      testcases: Array<{
        id: string;
        ac_id: string;
        title: string;
        steps: string[];
        expected_result: string;
      }>;
    }>;
    open_decisions: Array<{
      id: string;
      decision_type: string;
      title: string;
      todo_version: number;
      binding_hash: string;
      target_ref: string | null;
      run_id: string;
      revision_id: string;
      expires_at: string | null;
    }>;
    available_actions: string[];
  }

  const tasksMap = new Map<string, MockTaskState>();

  tasksMap.set('TASK-1024', {
    id: 'TASK-1024',
    project_id: 'mall-core',
    title: '订单列表按完整订单号精确查询',
    external_source: 'JIRA-4812',
    stage_label: '待确认方案与用例',
    state_version: 8,
    todo_version: 2,
    delivery_mode: 'SIMULATION',
    review_required: false,
    missing_admission_items: [],
    approved_plan_id: null,
    testing_started_at: null,
    current_revision_id: 'REV-1024-2',
    revisions: [
      {
        id: 'REV-1024-2',
        revision_no: 2,
        goal: '支持按完整订单号精确查询，清空条件恢复第一页',
        pinned_policy_release_id: 'policy-v2.4',
        workflow_release_id: 'wf-v2.2',
        parent_revision_id: 'REV-1024-1',
        delivery_mode: 'SIMULATION',
        fix_rounds_used: 1,
        fix_rounds_limit: 3,
        acceptance_criteria: [
          { id: 'A1', title: '精确查询订单号', expected: '仅返回 1 条命中订单', status: 'NOT_RUN' },
          { id: 'A2', title: '清空条件恢复分页', expected: '恢复第一页全部订单', status: 'NOT_RUN' },
        ],
      },
      {
        id: 'REV-1024-1',
        revision_no: 1,
        goal: '初版需求：仅支持精确查询订单号（历史版本）',
        pinned_policy_release_id: 'policy-v2.3',
        workflow_release_id: 'wf-v2.1',
        parent_revision_id: null,
        delivery_mode: 'SIMULATION',
        fix_rounds_used: 0,
        fix_rounds_limit: 3,
        acceptance_criteria: [
          { id: 'A1', title: '初版精确查询', expected: '历史记录', status: 'PASS' },
        ],
      },
    ],
    next_revision_draft: null,
    plan_versions: [
      {
        plan_version_id: 'PLAN-1024-1',
        plan_no: 1,
        run_id: 'RUN-TASK-1024-1',
        status: 'CURRENT',
        plan: '改造 shop-web 查询表单与 order-api 精确匹配接口',
        reason: null,
        testcase_digest: 'sha256:tc-digest-v1',
        confirmed_repos: ['shop-web', 'order-api'],
        repo_baselines: {
          'shop-web': 'a31f02c',
          'order-api': '87ca410',
          'mall-gateway': '2c11f90',
        },
        changed_ids: [],
        testcases: [
          {
            id: 'TC-1',
            ac_id: 'A1',
            title: '输入完整订单号精确命中',
            steps: ['打开订单列表', '输入完整订单号 ORD-9001', '点击查询'],
            expected_result: '仅返回 1 条命中订单',
          },
          {
            id: 'TC-2',
            ac_id: 'A2',
            title: '清空条件恢复默认列表',
            steps: ['点击清空条件'],
            expected_result: '恢复第一页全部订单',
          },
        ],
      },
    ],
    open_decisions: [
      {
        id: 'DEC-1024-PLAN',
        decision_type: 'PLAN_CONFIRM',
        title: '确认方案、用例与首轮修改仓库',
        todo_version: 2,
        binding_hash: 'sha256:plan1024v1',
        target_ref: 'PLAN-1024-1',
        run_id: 'RUN-TASK-1024-1',
        revision_id: 'REV-1024-2',
        expires_at: null,
      },
    ],
    available_actions: [],
  });

  for (let i = 1; i <= 24; i += 1) {
    const id = `TASK-11${String(i).padStart(2, '0')}`;
    tasksMap.set(id, {
      id,
      project_id: 'mall-core',
      title: i === 22 ? '分页第二页专属核验任务' : `商城回归子任务 #${i}`,
      external_source: `JIRA-50${i}`,
      stage_label: i % 3 === 0 ? '待确认整单交付' : '待确认方案与用例',
      state_version: 2,
      todo_version: 1,
      delivery_mode: 'SIMULATION',
      review_required: false,
      missing_admission_items: [],
      approved_plan_id: null,
      testing_started_at: null,
      current_revision_id: `REV-${id}-1`,
      revisions: [
        {
          id: `REV-${id}-1`,
          revision_no: 1,
          goal: `目标 #${i}`,
          pinned_policy_release_id: 'policy-v2.4',
          workflow_release_id: 'wf-v2.2',
          parent_revision_id: null,
          delivery_mode: 'SIMULATION',
          fix_rounds_used: 0,
          fix_rounds_limit: 3,
          acceptance_criteria: [{ id: 'A1', title: '基础核验', expected: '通过' }],
        },
      ],
      next_revision_draft: null,
      plan_versions: [],
      open_decisions: [],
      available_actions: [],
    });
  }

  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({
      status,
      contentType: 'application/json; charset=utf-8',
      body: JSON.stringify(body),
    });

  await page.route('**/v2/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method().toUpperCase();

    if (method !== 'GET') {
      const idem = req.headers()['idempotency-key'];
      if (idem) seenKeys.push(idem);
    }

    if (path === '/v2/me' && method === 'GET') {
      return json(route, {
        user: {
          id: 'wang',
          name: '王工',
          email: 'wang@corp.internal',
          dept: '订单交易组',
          org_id: 'org-1',
        },
        roles: ['DEVELOPER', 'PROJECT_POLICY_ADMIN', 'PROJECT_MANAGER', 'OPS', 'AUDITOR'],
        capabilities: {
          can_create_task: true,
          can_manage_project_policy: true,
          can_trigger_emergency_halt: true,
          can_verify_ops_safe_stop: true,
          can_review_quarantine: false,
          can_view_audit_logs: true,
        },
        milestone: 'V2-2',
        server_time: '2026-12-25T10:30:00Z',
      });
    }

    if (path === '/v2/health') {
      return json(route, {
        status: 'ok',
        milestone: 'V2-2',
        mode: 'CONTROLLED_DEV_SANDBOX',
        git_delivery_integration: 'DRY_RUN_SIMULATION_ONLY',
        external_mcp_required: false,
      });
    }

    if (path === '/v2/inbox' && method === 'GET') {
      const items = Array.from(tasksMap.values()).flatMap((t) =>
        t.open_decisions.map((d) => ({
          decision_id: d.id,
          task_id: t.id,
          task_title: t.title,
          project_id: t.project_id,
          revision_id: d.revision_id,
          revision_no: t.revisions[0]?.revision_no ?? 1,
          run_id: d.run_id,
          decision_type: d.decision_type,
          title: d.title,
          todo_version: d.todo_version,
          state_version: t.state_version,
          binding_hash: d.binding_hash,
          created_at: '2026-12-25T10:30:00Z',
          expires_at: d.expires_at,
          readonly_phase_note: null,
        })),
      );
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单交易组' },
        items,
      });
    }

    if (path === '/v2/tasks' && method === 'GET') {
      const q = (url.searchParams.get('q') ?? '').trim().toLowerCase();
      const stage = url.searchParams.get('stage') ?? '';
      const pageNum = Math.max(1, Number(url.searchParams.get('page') ?? '1'));
      const pageSize = Math.max(1, Number(url.searchParams.get('page_size') ?? '20'));

      let list = Array.from(tasksMap.values());
      if (q) {
        list = list.filter(
          (t) => t.id.toLowerCase().includes(q) || t.title.toLowerCase().includes(q),
        );
      }
      if (stage) {
        list = list.filter((t) => t.stage_label.includes(stage));
      }

      const total = list.length;
      const sliced = list.slice((pageNum - 1) * pageSize, pageNum * pageSize).map((t) => ({
        id: t.id,
        project_id: t.project_id,
        owner_user_id: 'wang',
        owner_name: '王工',
        title: t.title,
        external_source: t.external_source,
        current_revision_id: t.current_revision_id,
        revision_no: t.revisions[0]?.revision_no ?? 1,
        stage_label: t.stage_label,
        state_version: t.state_version,
        runs_count: 1,
        fix_rounds_used: t.revisions[0]?.fix_rounds_used ?? 0,
        fix_rounds_limit: 3,
        access_revoked: false,
        blocked_reason: null,
      }));
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单交易组' },
        pagination: { page: pageNum, page_size: pageSize, total },
        tasks: sliced,
      });
    }

    if (path === '/v2/tasks' && method === 'POST') {
      const body = req.postDataJSON() as Record<string, unknown>;
      // 校验 ff1da0f additionalProperties: false 不允许传 owner_user_id 或 delivery_mode
      if ('owner_user_id' in body || 'delivery_mode' in body) {
        return json(
          route,
          { error: { code: 'VALIDATION_ERROR', message: '额外字段不被 ff1da0f Create 允许' } },
          422,
        );
      }
      const id = `TASK-${nextTaskSeq++}`;
      const revId = `REV-${id}-1`;
      tasksMap.set(id, {
        id,
        project_id: String(body.project_id ?? 'mall-core'),
        title: String(body.title ?? '未命名草稿'),
        external_source:
          (body.primary_source as { external_id?: string } | undefined)?.external_id ?? '手工登记',
        stage_label: '草稿 / 待准入',
        state_version: 1,
        todo_version: 1,
        delivery_mode: 'SIMULATION',
        review_required: false,
        missing_admission_items: [],
        approved_plan_id: null,
        testing_started_at: null,
        current_revision_id: revId,
        revisions: [
          {
            id: revId,
            revision_no: 1,
            goal: String(body.goal ?? ''),
            pinned_policy_release_id: '',
            workflow_release_id: null,
            parent_revision_id: null,
            delivery_mode: null,
            fix_rounds_used: 0,
            fix_rounds_limit: 3,
            acceptance_criteria:
              (body.acceptance_criteria as Array<{ id: string; title: string; expected: string }>) ??
              [],
          },
        ],
        next_revision_draft: null,
        plan_versions: [],
        open_decisions: [],
        available_actions: [],
      });
      return json(
        route,
        {
          task_id: id,
          revision_id: revId,
          state_version: 1,
          status: 'DRAFT',
          missing_admission_items: [],
        },
        201,
      );
    }

    if (/^\/v2\/tasks\/[^/]+\/sources\/check-duplicates$/.test(path) && method === 'POST') {
      const body = req.postDataJSON() as { external_id?: string };
      // ff1da0f 直接返回 Duplicate[] 数组
      const matches =
        body.external_id?.toUpperCase() === 'JIRA-4812'
          ? [
              {
                task_id: 'TASK-1024',
                project_id: 'mall-core',
                title: '订单列表按完整订单号精确查询',
                owner_name: '王工',
                stage_label: '待确认方案与用例',
              },
            ]
          : [];
      return json(route, matches);
    }

    const patchTaskMatch = path.match(/^\/v2\/tasks\/([^/]+)$/);
    if (patchTaskMatch && method === 'PATCH') {
      const task = tasksMap.get(patchTaskMatch[1]!);
      if (!task) return json(route, { error: { code: 'TASK_NOT_FOUND', message: 'not found' } }, 404);
      const body = req.postDataJSON() as Record<string, unknown>;
      if (body.title) task.title = String(body.title);
      task.state_version += 1;
      return json(route, {
        task_id: task.id,
        revision_id: task.current_revision_id,
        state_version: task.state_version,
        status: 'DRAFT',
        missing_admission_items: task.missing_admission_items,
      });
    }

    const revMatch = path.match(/^\/v2\/tasks\/([^/]+)\/revisions$/);
    if (revMatch && method === 'POST') {
      const task = tasksMap.get(revMatch[1]!);
      if (!task) return json(route, { error: { code: 'TASK_NOT_FOUND', message: 'not found' } }, 404);
      const body = req.postDataJSON() as {
        expected_state_version: number;
        mode: 'SUBMIT_INITIAL' | 'SWITCH_NEW_REVISION';
        goal: string;
        acceptance_criteria: Array<{ id: string; title: string; expected: string }>;
        delivery_mode: 'SIMULATION' | 'REAL';
      };
      if (body.expected_state_version !== task.state_version) {
        return json(
          route,
          {
            error: {
              code: 'STALE_STATE_VERSION',
              message: '状态版本冲突',
              retryable: true,
              operation_id: 'op-rev-409',
              details: {
                current_state_version: task.state_version,
                expected_state_version: body.expected_state_version,
              },
            },
          },
          409,
        );
      }
      // ff1da0f 关键规则：422/428 受阻时后端也会保存并递增 state_version！
      if (body.mode === 'SUBMIT_INITIAL' && failNextSubmit422) {
        const missing = failNextSubmit422;
        failNextSubmit422 = null;
        task.state_version += 1;
        task.missing_admission_items = missing;
        task.stage_label = '准入受阻';
        return json(
          route,
          {
            error: {
              code: 'ADMISSION_BLOCKED',
              message: '准入检查未通过，请补齐缺失项',
              retryable: false,
              operation_id: 'op-adm-422',
              details: {
                missing_items: missing,
                field_errors: { goal: '目标范围描述过短，需补充可验证边界' },
              },
            },
          },
          422,
        );
      }
      if (body.mode === 'SUBMIT_INITIAL' && failNextSubmit428) {
        failNextSubmit428 = false;
        task.state_version += 1;
        task.stage_label = '准入受阻（软预算）';
        return json(
          route,
          {
            error: {
              code: 'SOFT_BUDGET_APPROVAL_REQUIRED',
              message: '触发项目软预算限额，需申请单次额度放行',
              retryable: false,
              operation_id: 'op-budget-428',
              details: { estimated_amount: 120, current_limit: 100 },
            },
          },
          428,
        );
      }

      task.state_version += 1;
      if (body.mode === 'SWITCH_NEW_REVISION') {
        const nextNo = (task.revisions[0]?.revision_no ?? 1) + 1;
        const newRevId = `REV-${task.id}-${nextNo}`;
        task.revisions.unshift({
          id: newRevId,
          revision_no: nextNo,
          goal: body.goal,
          pinned_policy_release_id: `policy-v2.${policyVersionNum}`,
          workflow_release_id: 'wf-v2.2',
          parent_revision_id: task.current_revision_id,
          delivery_mode: body.delivery_mode,
          fix_rounds_used: 0,
          fix_rounds_limit: 3,
          acceptance_criteria: body.acceptance_criteria,
        });
        task.current_revision_id = newRevId;
        task.next_revision_draft = null;
        task.stage_label = '只读规划中（新版）';
        return json(
          route,
          {
            task_id: task.id,
            revision_id: newRevId,
            run_id: `RUN-${task.id}-2`,
            state_version: task.state_version,
            pinned_policy_release_id: `policy-v2.${policyVersionNum}`,
            workflow_release_id: 'wf-v2.2',
            operation_id: 'op-switch-rev',
          },
          202,
        );
      }

      task.missing_admission_items = [];
      task.stage_label = '只读规划中';
      return json(
        route,
        {
          task_id: task.id,
          revision_id: task.current_revision_id,
          run_id: `RUN-${task.id}-1`,
          state_version: task.state_version,
          pinned_policy_release_id: `policy-v2.${policyVersionNum}`,
          workflow_release_id: 'wf-v2.2',
          operation_id: 'op-submit-init',
        },
        202,
      );
    }

    const resumeMatch = path.match(/^\/v2\/tasks\/([^/]+)\/admission\/resume$/);
    if (resumeMatch && method === 'POST') {
      const task = tasksMap.get(resumeMatch[1]!);
      if (!task) return json(route, { error: { code: 'TASK_NOT_FOUND', message: 'not found' } }, 404);
      const body = req.postDataJSON() as { expected_state_version: number };
      if (body.expected_state_version !== task.state_version) {
        return json(
          route,
          {
            error: {
              code: 'STALE_STATE_VERSION',
              message: 'resume 版本未同步',
              retryable: true,
              operation_id: 'op-res-409',
              details: {
                current_state_version: task.state_version,
                expected_state_version: body.expected_state_version,
              },
            },
          },
          409,
        );
      }
      task.state_version += 1;
      task.review_required = false;
      task.missing_admission_items = [];
      task.stage_label = '只读规划中（已确认继续）';
      return json(
        route,
        {
          task_id: task.id,
          revision_id: task.current_revision_id,
          run_id: `RUN-${task.id}-1`,
          state_version: task.state_version,
          pinned_policy_release_id: `policy-v2.${policyVersionNum}`,
          workflow_release_id: 'wf-v2.2',
          operation_id: 'op-resume',
        },
        202,
      );
    }

    const draftMatch = path.match(/^\/v2\/tasks\/([^/]+)\/next-revision-draft$/);
    if (draftMatch && method === 'PUT') {
      const task = tasksMap.get(draftMatch[1]!);
      if (!task) return json(route, { error: { code: 'TASK_NOT_FOUND', message: 'not found' } }, 404);
      const body = req.postDataJSON() as {
        goal: string;
        acceptance_criteria: Array<{ id: string; title: string; expected: string }>;
        change_reason?: string | null;
      };
      task.next_revision_draft = {
        goal: body.goal,
        acceptance_criteria: body.acceptance_criteria,
        change_reason: body.change_reason ?? null,
      };
      return json(route, { task_id: task.id, state_version: task.state_version });
    }

    const tcMatch = path.match(/^\/v2\/tasks\/([^/]+)\/plans\/([^/]+)\/testcases$/);
    if (tcMatch && method === 'PUT') {
      const task = tasksMap.get(tcMatch[1]!);
      const plan = task?.plan_versions.find((p) => p.plan_version_id === tcMatch[2]);
      if (!task || !plan) return json(route, { error: { code: 'RESOURCE_NOT_FOUND' } }, 404);
      const body = req.postDataJSON() as {
        testcases: MockTaskState['plan_versions'][0]['testcases'];
        plan?: string;
      };
      plan.testcases = body.testcases;
      if (body.plan) plan.plan = body.plan;
      plan.testcase_digest = `sha256:tc-digest-v${task.todo_version + 1}`;
      task.todo_version += 1;
      if (task.open_decisions[0]) task.open_decisions[0].todo_version = task.todo_version;
      return json(route, {
        task_id: task.id,
        state_version: task.state_version,
        decision_id: task.open_decisions[0]?.id ?? 'DEC-1024-PLAN',
        plan_version_id: plan.plan_version_id,
        todo_version: task.todo_version,
        testcase_digest: plan.testcase_digest,
      });
    }

    const suppMatch = path.match(/^\/v2\/tasks\/([^/]+)\/plans\/([^/]+)\/steps-supplement$/);
    if (suppMatch && method === 'POST') {
      const task = tasksMap.get(suppMatch[1]!);
      const plan = task?.plan_versions.find((p) => p.plan_version_id === suppMatch[2]);
      if (!task || !plan) return json(route, { error: { code: 'RESOURCE_NOT_FOUND' } }, 404);
      const body = req.postDataJSON() as { changed_testcases: Array<{ id: string; steps: string[] }> };
      const changedIds: string[] = [];
      for (const ch of body.changed_testcases) {
        const tc = plan.testcases.find((item) => item.id === ch.id);
        if (tc) {
          tc.steps = ch.steps;
          changedIds.push(tc.id);
        }
      }
      plan.changed_ids = changedIds;
      task.state_version += 1;
      task.todo_version += 1;
      task.stage_label = '待局部重确认（仅补步骤）';
      task.open_decisions = [
        {
          id: 'DEC-1024-SUPP',
          decision_type: 'STEPS_SUPPLEMENT_CONFIRM',
          title: '重新确认变化的完整用例（沿用未变项与方案）',
          todo_version: task.todo_version,
          binding_hash: 'sha256:supp1',
          target_ref: plan.plan_version_id,
          run_id: plan.run_id,
          revision_id: task.current_revision_id,
          expires_at: null,
        },
      ];
      return json(route, {
        task_id: task.id,
        state_version: task.state_version,
        decision_id: 'DEC-1024-SUPP',
        plan_version_id: plan.plan_version_id,
        todo_version: task.todo_version,
        testcase_digest: plan.testcase_digest,
      });
    }

    const resolveMatch = path.match(/^\/v2\/decisions\/([^/]+)\/resolve$/);
    if (resolveMatch && method === 'POST') {
      const decId = resolveMatch[1]!;
      const task = Array.from(tasksMap.values()).find((t) =>
        t.open_decisions.some((d) => d.id === decId),
      );
      if (!task) return json(route, { error: { code: 'RESOURCE_NOT_FOUND' } }, 404);
      if (failNextResolve409) {
        failNextResolve409 = false;
        task.state_version += 1;
        return json(
          route,
          {
            error: {
              code: 'STALE_STATE_VERSION',
              message: '任务状态已在另一窗口更新，请刷新后重新核对。',
              retryable: true,
              operation_id: 'op-409-sim',
              details: {
                current_state_version: task.state_version,
                expected_state_version: task.state_version - 1,
                current_todo_version: task.todo_version,
              },
            },
          },
          409,
        );
      }

      const body = req.postDataJSON() as Record<string, unknown>;
      lastResolveBody = body;
      task.state_version += 1;
      if (body.action === 'REJECT_REPLAN') {
        const prev = task.plan_versions[0]!;
        prev.status = 'REJECTED';
        prev.rejection_reason = String(body.reason ?? '需补充用例');
        const nextPlanId = `PLAN-${task.id}-${prev.plan_no + 1}`;
        task.plan_versions.unshift({
          plan_version_id: nextPlanId,
          plan_no: prev.plan_no + 1,
          run_id: prev.run_id,
          status: 'CURRENT',
          plan: `${prev.plan}（已按退回意见补充校验与异常边界）`,
          reason: null,
          testcase_digest: 'sha256:tc-digest-plan2',
          confirmed_repos: prev.confirmed_repos,
          repo_baselines: prev.repo_baselines,
          changed_ids: [],
          testcases: [
            ...prev.testcases,
            {
              id: 'TC-3',
              ac_id: 'A3',
              title: '异常订单号明确区分未找到与接口错误',
              steps: ['输入不存在订单号 ORD-NONE', '核对空态提示'],
              expected_result: '提示订单未找到而非报错',
            },
          ],
        });
        task.todo_version += 1;
        task.open_decisions[0]!.todo_version = task.todo_version;
        task.open_decisions[0]!.target_ref = nextPlanId;
        return json(
          route,
          {
            decision_id: decId,
            resolution_id: 'RES-REPLAN',
            status: 'APPLIED',
            state_version: task.state_version,
            operation_id: 'op-replan',
          },
          202,
        );
      }

      if (body.action === 'CONFIRM' && decId === 'DEC-1024-PLAN') {
        task.stage_label = '方案已确认 · 待首次开测';
        task.open_decisions = [];
        task.approved_plan_id = task.plan_versions[0]?.plan_version_id ?? null;
        task.available_actions = ['STEPS_SUPPLEMENT'];
      } else {
        task.stage_label = '已确认局部步骤补充';
        task.open_decisions = [];
      }
      return json(
        route,
        {
          decision_id: decId,
          resolution_id: 'RES-CONFIRM',
          status: 'ACCEPTED',
          state_version: task.state_version,
          operation_id: 'op-confirm',
        },
        202,
      );
    }

    const detailMatch = path.match(/^\/v2\/tasks\/([^/]+)$/);
    if (detailMatch && method === 'GET') {
      const task = tasksMap.get(detailMatch[1]!);
      if (!task) return json(route, { error: { code: 'TASK_NOT_FOUND' } }, 404);
      const revId = url.searchParams.get('revision_id') ?? task.current_revision_id;
      const currentRev =
        task.revisions.find((r) => r.id === task.current_revision_id) ?? task.revisions[0]!;
      const viewingRev = task.revisions.find((r) => r.id === revId) ?? currentRev;
      const isHistory = viewingRev.id !== currentRev.id;
      return json(route, {
        task: {
          id: task.id,
          project_id: task.project_id,
          owner_user_id: 'wang',
          owner_name: '王工',
          title: task.title,
          external_source: task.external_source,
          stage_label: task.stage_label,
          state_version: task.state_version,
          can_decide: true,
          readonly_workspace_only: false,
          active_run_id: `RUN-${task.id}-1`,
          current_revision_id: task.current_revision_id,
          review_required: task.review_required,
        },
        revision: viewingRev,
        current_revision: currentRev,
        viewing_revision: viewingRev,
        is_viewing_history: isHistory,
        revisions: task.revisions,
        runs: [
          {
            id: `RUN-${task.id}-1`,
            run_no: 1,
            node_id: 'runner-sh-02',
            status: 'RUNNING',
            attempt_fence_token: 1,
            summary: '只读规划完成，等待本人确认',
            approved_plan_id: task.approved_plan_id,
            testing_started_at: task.testing_started_at,
          },
        ],
        open_decisions: isHistory ? [] : task.open_decisions,
        artifacts: [],
        delivery_repositories: [
          {
            repo_key: 'shop-web',
            mode: 'SIMULATION',
            action_kind: 'CREATE_MR',
            tested_commit: 'a31f02c',
            target_branch: 'main',
            mr_ref: null,
            mr_url: null,
            repo_status: 'PENDING',
            merge_state: 'NOT_DELIVERED',
            summary: '前端查询表单',
          },
          {
            repo_key: 'mall-gateway',
            mode: 'SIMULATION',
            action_kind: 'PLANNED_NOOP',
            tested_commit: '2c11f90',
            target_branch: 'main',
            mr_ref: null,
            mr_url: null,
            repo_status: 'NOOP',
            merge_state: 'NOOP',
            summary: '仅联调只读',
          },
        ],
        available_actions: task.available_actions,
        plan_versions: task.plan_versions,
        missing_admission_items: task.missing_admission_items,
        emergency_halts: activeHalts,
        next_revision_draft: task.next_revision_draft,
      });
    }

    if (/^\/v2\/tasks\/[^/]+\/timeline$/.test(path)) {
      return json(route, { task_id: 'TASK-1024', last_sequence: 1, has_more: false, events: [] });
    }

    // 保持 SSE 请求处于未结束的挂起连接态（避免 route.fulfill 立即 EOF 触发断线锁止）
    if (/^\/v2\/tasks\/[^/]+\/events$/.test(path)) {
      await new Promise<void>(() => {
        // intentionally pending until page/context closes
      });
      return;
    }

    if (path === '/v2/deliveries') {
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单交易组' },
        summary: { pending_confirm: 1, unknown_reconcile: 0, partial: 0, verified_mr: 0, simulated: 1 },
        repositories: [],
      });
    }

    if (path === '/v2/projects/mall-core/readiness' && method === 'GET') {
      return json(route, {
        project_id: 'mall-core',
        name: '核心商城项目',
        policy_version: `policy-v2.${policyVersionNum}`,
        policy_updated_by: 'wang',
        policy_updated_at: '2026-12-25T10:30:00Z',
        readiness_status: 'READY',
        blocking_reasons: [],
        emergency_halts: activeHalts,
        repositories: [
          { repo_key: 'shop-web', target_branch: 'main', node: 'runner-sh-02', status: 'READY', baseline: 'a31f02c' },
          { repo_key: 'order-api', target_branch: 'main', node: 'runner-sh-02', status: 'READY', baseline: '87ca410' },
          { repo_key: 'mall-gateway', target_branch: 'main', node: 'runner-sh-02', status: 'INTEGRATION_ONLY', baseline: '2c11f90' },
        ],
        checks: [
          { key: 'automated_test', name: '自动化测试', kind: 'MANDATORY', enabled: true },
          { key: 'independent_review', name: '独立只读审查', kind: 'MANDATORY', enabled: true },
          { key: 'sanitization_guard', name: '自动脱敏与原件隔离', kind: 'MANDATORY', enabled: true },
          { key: 'owner_gate_confirm', name: '本人强绑定闸门确认', kind: 'MANDATORY', enabled: true },
          { key: 'sast_scan', name: '静态安全扫描（SAST）', kind: 'PROJECT_OPTIONAL', enabled: optionalSastEnabled },
        ],
      });
    }

    if (path === '/v2/projects/mall-core/policy-packs' && method === 'POST') {
      const body = req.postDataJSON() as Record<string, unknown>;
      if ('expected_policy_version' in body) {
        return json(
          route,
          { error: { code: 'VALIDATION_ERROR', message: 'Policy 不允许额外字段' } },
          422,
        );
      }
      const checks = (body.optional_checks as Array<{ key: string; enabled: boolean }>) ?? [];
      const sast = checks.find((c) => c.key === 'sast_scan');
      if (sast) optionalSastEnabled = sast.enabled;
      policyVersionNum += 1;
      return json(route, {
        operation_id: 'op-policy-pack',
        updated: true,
        policy_version: `policy-v2.${policyVersionNum}`,
      });
    }

    if (path === '/v2/admin/emergency-halts' && method === 'POST') {
      const body = req.postDataJSON() as {
        scope_type: 'PROJECT' | 'GLOBAL';
        scope_id: string;
        active: boolean;
        reason: string;
      };
      if (body.active) {
        activeHalts = [
          {
            scope_type: body.scope_type,
            scope_id: body.scope_id,
            reason: body.reason,
            actor_id: 'wang',
            updated_at: '2026-12-25T11:05:00Z',
          },
          ...activeHalts.filter(
            (h) => !(h.scope_type === body.scope_type && h.scope_id === body.scope_id),
          ),
        ];
      } else {
        activeHalts = activeHalts.filter(
          (h) => !(h.scope_type === body.scope_type && h.scope_id === body.scope_id),
        );
      }
      return json(route, {
        operation_id: 'op-halt-01',
        updated: true,
        policy_version: null,
      });
    }

    if (path === '/v2/admin/budget-overrides' && method === 'POST') {
      return json(route, {
        operation_id: 'op-budget-ovr-01',
        updated: true,
        policy_version: null,
      });
    }

    if (path === '/v2/admin/nodes' && method === 'GET') {
      return json(route, [
        {
          node_id: 'runner-sh-02',
          status: 'ONLINE',
          capabilities: ['docker', 'ego-browser'],
          task_ids: ['TASK-1024'],
          queued: 0,
          heartbeat: '2026-12-25T11:00:00Z',
        },
      ]);
    }

    return json(route, { error: { code: 'RESOURCE_NOT_FOUND', message: path } }, 404);
  });

  return {
    injectNextResolve409: () => {
      failNextResolve409 = true;
    },
    injectNextSubmit422: (missingItems: string[]) => {
      failNextSubmit422 = missingItems;
    },
    injectNextSubmit428: () => {
      failNextSubmit428 = true;
    },
    getIdempotencyKeys: () => [...seenKeys],
    getLastResolveBody: () => lastResolveBody,
  };
}
