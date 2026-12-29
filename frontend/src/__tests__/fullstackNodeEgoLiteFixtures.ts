import type { TaskDetailCore, TaskRevisionDetail } from '../api/types';
import type { ExecutionView, TaskTestReportsResponse } from '../api/wave2Types';

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

export const SAMPLE_TASK: TaskDetailCore = {
  id: 'TASK-3096',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '独立执行节点与 Ego Lite 自测闭环验证',
  external_source: 'JIRA-3096',
  stage_label: '自动测试中',
  state_version: 15,
  can_decide: true,
  readonly_workspace_only: false,
  active_run_id: 'RUN-3096-1',
};

export const SAMPLE_REVISION: TaskRevisionDetail = {
  id: 'REV-3096-1',
  revision_no: 1,
  goal: '完成全栈独立节点调度与 Ego Lite 独立 Profile 自测',
  pinned_policy_release_id: 'policy-v2.4',
  delivery_mode: 'SIMULATION',
  fix_rounds_used: 1,
  fix_rounds_limit: 3,
  browser_runner: 'ego_lite',
  browser_profile_policy: 'ISOLATED_EPHEMERAL',
  acceptance_criteria: [
    { id: 'A1', title: '订单页展示已支付状态', status: 'PASS', evidence: 'Ego Lite 脱敏核验' },
  ],
};

export const FULL_INFRA_7_PLUS_1_PAYLOAD = {
  overall_status: 'READY',
  mode: 'PILOT',
  checked_at: '2026-12-29T09:30:00Z',
  summary: '7+1 全栈探针通过（cookie=session_secret_999 path=/Users/owner/private/key.pem）',
  components: {
    gitlab: { status: 'READY', mode: 'GITLAB_V4', checked_at: '2026-12-29T09:30:00Z', summary: 'D2 令牌与本人映射就绪', token: 'glpat-secret-unit-111' },
    docker: { status: 'READY', mode: 'DOCKER', checked_at: '2026-12-29T09:30:00Z', summary: '非 Root 镜像核验通过' },
    minio: { status: 'READY', mode: 'S3', checked_at: '2026-12-29T09:30:00Z', summary: '双桶 + review.sock 跨桶隔离通过', secret_key: 's3-unit-secret-222' },
    temporal: { status: 'READY', mode: 'TEMPORAL', checked_at: '2026-12-29T09:30:00Z', summary: '命名空间 default 就绪' },
    oidc: { status: 'READY', mode: 'OIDC', checked_at: '2026-12-29T09:30:00Z', summary: '回调白名单核验通过' },
    ai_executor: { status: 'READY', mode: 'CLI_AGENT', checked_at: '2026-12-29T09:30:00Z', summary: '三角色独立会话就绪' },
    execution_node: { status: 'READY', mode: 'TEMPORAL_NODE', checked_at: '2026-12-29T09:30:00Z', summary: '在线 1 台 · 槽位 1/4' },
    browser_runner: { status: 'READY', mode: 'EGO_LITE_ENABLED', checked_at: '2026-12-29T09:30:00Z', summary: 'Playwright 就绪 · Ego Lite v2.3.1 就绪' },
  },
};

export const LEGACY_INFRA_6_PAYLOAD = {
  overall_status: 'READY',
  mode: 'PILOT',
  checked_at: '2026-12-29T09:10:00Z',
  summary: '旧 6 项探针就绪',
  components: {
    gitlab: { status: 'READY', mode: 'SANDBOX', summary: '就绪' },
    docker: { status: 'READY', mode: 'LOOPBACK', summary: '就绪' },
    minio: { status: 'READY', mode: 'DIRECTORY', summary: '就绪' },
    temporal: { status: 'READY', mode: 'LOCAL', summary: '就绪' },
    oidc: { status: 'READY', mode: 'SANDBOX', summary: '就绪' },
    ai_executor: { status: 'READY', mode: 'DETERMINISTIC', summary: '就绪' },
  },
};

export const SAMPLE_ADMIN_NODES_RESPONSE = {
  items: [
    {
      node_id: 'mn01-node-01',
      status: 'ONLINE',
      deployment_mode: 'LOCAL_ISOLATED',
      temporal_task_queue: 'orchestrail-node-mn01-node-01',
      capabilities: ['order-api', 'shop-web', 'docker', 'cli_agent:engineer', 'browser:playwright_chromium', 'browser:ego_lite'],
      browser_runners: ['playwright_chromium', 'ego_lite'],
      max_concurrency: 4,
      active_runs: 1,
      docker_ready: true,
      last_heartbeat_at: '2026-12-29T09:30:00Z',
      preview_proxy_endpoint: 'http://127.0.0.1:9999/secret-proxy',
    },
    {
      node_id: 'mn02-node-02',
      status: 'DRAINING',
      deployment_mode: 'REMOTE_NODE',
      temporal_task_queue: 'orchestrail-node-mn02-node-02',
      capabilities: ['docker', 'browser:playwright_chromium'],
      browser_runners: ['playwright_chromium'],
      max_concurrency: 2,
      active_runs: 1,
      docker_ready: true,
      last_heartbeat_at: '2026-12-29T09:29:55Z',
    },
  ],
  summary: { online: 1, draining: 1, offline: 0, total_slots: 6, used_slots: 2 },
};

export const SAMPLE_EXECUTION_ONLINE: ExecutionView = {
  run_id: 'RUN-3096-1',
  stage: 'TEST',
  phase: 'TEST',
  state_version: 15,
  available_actions: ['PAUSE', 'CANCEL'],
  confirmed_repos: ['order-api', 'shop-web'],
  writable_repos: ['order-api', 'shop-web'],
  node_id: 'mn01-node-01',
  node_status: 'ONLINE',
  temporal_dispatch: {
    dispatch_mode: 'TEMPORAL',
    namespace: 'default',
    task_queue: 'orchestrail-node-mn01-node-01',
    workflow_id: 'run-3096-1',
    outbox_status: 'ACKED',
    last_dispatched_at: '2026-12-29T09:29:41Z',
  },
  browser_runner_mode: 'ego_lite',
  browser_profile_policy: 'ISOLATED_EPHEMERAL',
};

export const SAMPLE_TEST_REPORTS: TaskTestReportsResponse = {
  fix_rounds_used: 1,
  fix_rounds_limit: 3,
  rounds: [
    {
      round_no: 1,
      run_id: 'RUN-3096-1',
      tested_commits_map: { 'order-api': 'a31f02c', 'shop-web': 'b72e901' },
      outcome_category: 'PASS',
      env_retry_count: 0,
      counts_against_fix_limit: false,
      executed_node_id: 'mn01-node-01',
      browser_run: {
        runner_mode: 'ego_lite',
        runner_version: '2.3.1',
        profile_policy: 'ISOLATED_EPHEMERAL',
        task_space_name: 'orchestrail-run3096-r1',
        user_takeover_detected: true,
        finished_cleanly: true,
        sanitized_screenshot_count: 2,
        quarantined_count: 0,
      },
      ac_results: [
        {
          ac_id: 'A1',
          status: 'PASS',
          outcome_category: 'PASS',
          expected: '展示已支付状态',
          actual: '页面显示 paid',
          sanitized_screenshots: [
            { id: 'ART-CLEAN-1', title: '订单列表脱敏截图 #1', caption: '首屏状态核验' },
            { id: 'ART-CLEAN-2', title: '订单详情脱敏截图 #2', caption: '详情页核验' },
          ],
          quarantined_count: 0,
        },
        {
          ac_id: 'A2',
          status: 'INSUFFICIENT_EVIDENCE',
          outcome_category: 'EVIDENCE_INCOMPLETE',
          expected: '无敏感信息',
          actual: '命中手机号脱敏隔离',
          sanitized_screenshots: [],
          quarantined_count: 1,
        },
      ],
    },
  ],
};
