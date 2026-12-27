import { execFileSync, spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { expect, test } from '@playwright/test';

const BACKEND_PORT = 18125;
const FRONTEND_PORT = 14176;
const REPO_ROOT = path.resolve(process.cwd(), '..');
const BACKEND_DIR = process.env.LIVE_BACKEND_DIR
  ? path.resolve(process.env.LIVE_BACKEND_DIR)
  : REPO_ROOT;
const HAS_WAVE3_PILOT = fs.existsSync(
  path.join(BACKEND_DIR, 'src/orchestrail_v2/api/pilot.py'),
);
const TMP_DIR = fs.mkdtempSync(path.join(os.tmpdir(), `orchestrail-pilot-live-${process.pid}-`));
const TMP_DB = path.join(TMP_DIR, 'pilot-live.db');
const TMP_LAB = path.join(TMP_DIR, 'lab');

let backendProc: ChildProcess | null = null;
let viteProc: ChildProcess | null = null;

function pilotEnv(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    ORCHESTRAIL_ENV: 'dev',
    ORCHESTRAIL_ALLOW_SANDBOX_AUTH: 'true',
    ORCHESTRAIL_EXECUTION: 'true',
    ORCHESTRAIL_LOCAL_PILOT: 'true',
    ORCHESTRAIL_DATABASE_URL: `sqlite:///${TMP_DB}`,
    ORCHESTRAIL_LAB: TMP_LAB,
  };
  delete env.ORCHESTRAIL_MINIO;
  delete env.ORCHESTRAIL_DOCKER_IMAGE;
  return env;
}

async function waitForHttp(url: string, timeoutMs = 25_000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

function startBackend(): ChildProcess {
  return spawn(
    'uv',
    [
      'run',
      'uvicorn',
      'orchestrail_v2.api.app:create_app',
      '--factory',
      '--host',
      '127.0.0.1',
      '--port',
      String(BACKEND_PORT),
    ],
    { cwd: BACKEND_DIR, env: pilotEnv(), stdio: 'ignore', detached: true },
  );
}

function runWorkerTick(rounds = 1): void {
  for (let i = 0; i < rounds; i += 1) {
    execFileSync('uv', ['run', 'python', '-m', 'orchestrail_v2.api.worker', '--once'], {
      cwd: BACKEND_DIR,
      env: pilotEnv(),
      stdio: 'pipe',
    });
  }
}

function runBackendPython(code: string): string {
  return execFileSync('uv', ['run', 'python', '-c', code], {
    cwd: BACKEND_DIR,
    env: pilotEnv(),
    encoding: 'utf8',
  }).trim();
}

function startVite(): ChildProcess {
  return spawn(
    'npx',
    ['vite', '--host', '127.0.0.1', '--port', String(FRONTEND_PORT), '--strictPort'],
    {
      cwd: process.cwd(),
      env: { ...process.env, VITE_API_TARGET: `http://127.0.0.1:${BACKEND_PORT}` },
      stdio: 'ignore',
      detached: true,
    },
  );
}

async function stopProcess(proc: ChildProcess | null): Promise<void> {
  if (!proc || !proc.pid) return;
  const pid = proc.pid;
  try {
    process.kill(-pid, 'SIGTERM');
  } catch {
    try {
      proc.kill('SIGTERM');
    } catch {
      // already gone
    }
  }
  await new Promise<void>((resolve) => {
    const timer = setTimeout(() => {
      try {
        process.kill(-pid, 'SIGKILL');
      } catch {
        // ignore
      }
      resolve();
    }, 2500);
    proc.once('exit', () => {
      clearTimeout(timer);
      resolve();
    });
  });
}

test.describe('Wave 3A REAL 本地试点真实后端端到端 E2E（8727f1b 裸仓 + Fake GitLab）', () => {
  test.beforeAll(async () => {
    if (!HAS_WAVE3_PILOT) return;
    fs.mkdirSync(TMP_LAB, { recursive: true });
    backendProc = startBackend();
    await waitForHttp(`http://127.0.0.1:${BACKEND_PORT}/v2/health`);
    viteProc = startVite();
    await waitForHttp(`http://127.0.0.1:${FRONTEND_PORT}/`);
  });

  test.afterAll(async () => {
    await stopProcess(viteProc);
    await stopProcess(backendProc);
    viteProc = null;
    backendProc = null;
    if (fs.existsSync(TMP_DIR)) {
      fs.rmSync(TMP_DIR, { recursive: true, force: true });
    }
  });

  test('REAL 试点全链路：真实交付(零 409) → MR 刷新 → 三合一验收 → 24h 原版重启 → 退回原 MR 四分支再交付 → 结案与重开', async ({
    browser,
  }) => {
    test.skip(!HAS_WAVE3_PILOT, '当前后端不含 Wave 3A pilot.py，跳过 REAL 本地试点 live 演练');
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    const pageErrors: string[] = [];
    const consoleErrors: string[] = [];
    page.on('pageerror', (e) => pageErrors.push(String(e)));

    try {
      // 1. 核验 /v2/health 启用 REAL 本地试点与 ai_executor_mode，并 Cookie 登录 wang
      const health = await (await fetch(`http://127.0.0.1:${BACKEND_PORT}/v2/health`)).json();
      expect(health.milestone).toBe('V2-3');
      expect(health.real_delivery_enabled).toBe(true);
      expect(['deterministic', 'openai_compat', 'cli_agent', 'hybrid']).toContain(
        health.ai_executor_mode,
      );

      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/`);
      await expect(page.getByTestId('unauthenticated-view')).toBeVisible();
      await page.locator('[data-cookie-login="wang"]').click();
      await expect(page.getByTestId('view-workbench')).toBeVisible();
      page.on('console', (m) => {
        if (m.type() === 'error') consoleErrors.push(m.text());
      });

      // 2. 新建 REAL 交付模式任务并提交准入
      await page.getByTestId('new-task-btn').click();
      await expect(page.getByTestId('view-task-composer')).toBeVisible();
      await page.getByTestId('composer-title-input').fill('Wave 3A REAL 本地试点交付');
      await page.getByTestId('composer-goal-input').fill('显示 paid');
      await page.getByTestId('delivery-mode-real-btn').click();
      await page.getByTestId('ac-title-0').fill('查看订单状态');
      await page.getByTestId('ac-expected-0').fill('paid');
      await page.getByTestId('save-draft-btn').click();
      await expect(page.getByTestId('draft-saved-banner')).toContainText('草稿已保存（');

      const receiptText = await page.getByTestId('draft-saved-banner').innerText();
      const createdTaskId = receiptText.match(/草稿已保存（([A-Za-z0-9_-]+)\s*·/)![1]!;
      await page.getByTestId('submit-initial-revision-btn').click();
      await expect(page.getByTestId('view-task-detail')).toBeVisible();

      // 3. 规划 -> 核验规划阶段真实 AI 元数据 -> PLAN_CONFIRM -> 逐仓写授权 -> 推进至 PREFLIGHT
      runWorkerTick(1);
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await expect(page.getByTestId('ai-execution-progress-card')).toBeVisible();
      await page.locator('[data-task-tab="plan"]').click();
      await expect(page.getByTestId('plan-ai-meta-strip')).toBeVisible();
      await expect(page.getByTestId('plan-driver-badge')).toContainText(health.ai_executor_mode);
      await expect(page.locator('[data-decision-action="primary"]')).toBeEnabled();
      await page.locator('[data-decision-action="primary"]').click();
      await expect(page.getByTestId('task-write-notice')).toContainText(/命令已受理|决定已生效/);

      runWorkerTick(1);
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await page.locator('[data-task-tab="verify"]').click();
      await expect(page.getByTestId('repo-write-grants-panel')).toBeVisible();
      await page.getByTestId('repo-grant-reason-input').fill('REAL 本地试点逐仓授权');
      await page.getByTestId('submit-repo-write-grants-btn').click();
      await expect(page.getByTestId('task-write-notice')).toContainText('已提交本版本逐仓写授权');

      const advanceToPreflight = async () => {
        for (let step = 0; step < 8; step += 1) {
          runWorkerTick(1);
          const stage = await page.evaluate(async (tid) => {
            const res = await fetch(`/v2/tasks/${tid}/execution`, { credentials: 'include' });
            const body = await res.json();
            return body?.stage ?? '';
          }, createdTaskId);
          if (stage === 'PREFLIGHT') break;
        }
      };
      await advanceToPreflight();

      // 3.5 核验执行进度卡与独立审查面板展示后端真实 AI 扩展字段（executor_mode / model_id / token_usage / cost_usd / 隔离会话标识）
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await expect(page.getByTestId('ai-execution-progress-card')).toBeVisible();
      await expect(page.getByTestId('ai-driver-mode-badge')).toContainText(health.ai_executor_mode);
      await expect(page.getByTestId('ai-model-id-chip')).toContainText(/model:\s*\S+/);
      const liveExec = await page.evaluate(async (tid) => {
        const res = await fetch(`/v2/tasks/${tid}/execution`, { credentials: 'include' });
        return res.json();
      }, createdTaskId);
      expect(liveExec.executor_mode).toBe(health.ai_executor_mode);
      expect(liveExec.token_usage).toEqual(
        expect.objectContaining({
          prompt_tokens: expect.any(Number),
          completion_tokens: expect.any(Number),
          total_tokens: expect.any(Number),
        }),
      );
      expect(typeof liveExec.cost_usd).toBe('string');

      await page.locator('[data-task-tab="verify"]').click();
      await expect(page.getByTestId('independent-review-panel')).toBeVisible();
      await expect(page.getByTestId('review-ai-meta-strip')).toBeVisible();
      await expect(page.getByTestId('review-model-chip')).toContainText(/审查模型:\s*\S+/);
      await expect(page.getByTestId('review-isolation-badge')).toBeVisible();

      // 4. 真实交付预检 + resolve -> 最新 state_version -> execute（硬断言零 409）
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await page.locator('[data-task-tab="delivery"]').click();
      await expect(page.getByTestId('real-delivery-mode-banner')).toContainText('真实受控交付');
      await expect(page.getByTestId('no-auto-merge-commitment')).toContainText('本平台绝不自动合并');

      await page.getByTestId('rebuild-delivery-preflight-btn').click();
      await expect(page.getByTestId('preflight-result-box')).toBeVisible();
      await expect(page.getByTestId('execute-real-delivery-btn')).toBeEnabled();

      const resolvePromise = page.waitForResponse(
        (res) => res.url().includes('/decisions/') && res.url().includes('/resolve'),
      );
      const executePromise = page.waitForResponse(
        (res) => res.url().includes('/deliveries/execute') && res.request().method() === 'POST',
      );
      await page.getByTestId('execute-real-delivery-btn').click();
      const resolveRes = await resolvePromise;
      const executeRes = await executePromise;
      expect(resolveRes.status()).toBe(202);
      expect(executeRes.status()).toBe(200);
      const execJson = await executeRes.json();
      expect(execJson.delivery_status).toBe('ALL_VERIFIED');
      expect(execJson.real_remote_writes).toBeGreaterThan(0);
      expect(execJson.can_enter_acceptance).toBe(true);

      // 5. 三合一验收工作区：同源 /preview + Fake GitLab MR JSON + 只读刷新合并状态
      await page.locator('[data-task-tab="acceptance"]').click();
      await expect(page.getByTestId('acceptance-three-in-one-strip')).toBeVisible();
      const previewHref = await page.getByTestId('strip-open-preview-link').getAttribute('href');
      expect(previewHref).toMatch(/^\/preview\/.+\//);

      const probe = await page.evaluate(
        async ({ href, tid }) => {
          const orderRes = await fetch(`${href}api/order`, { credentials: 'include' });
          const wsRes = await fetch(`/v2/tasks/${tid}/acceptance-workspace`, { credentials: 'include' });
          const ws = await wsRes.json();
          const firstMrRepo = ws.repositories.find((r: { mr_url?: string | null }) => r.mr_url);
          const mrRes = await fetch(firstMrRepo.mr_url, { credentials: 'include' });
          return {
            orderStatus: orderRes.status,
            orderJson: await orderRes.json(),
            mrStatus: mrRes.status,
            mrJson: await mrRes.json(),
            testedCommit: firstMrRepo.tested_commit,
            leaseId: ws.preview_service.lease_id as string,
          };
        },
        { href: previewHref!, tid: createdTaskId },
      );
      expect(probe.orderStatus).toBe(200);
      expect(probe.orderJson).toEqual({ status: 'paid' });
      expect(probe.mrStatus).toBe(200);
      expect(probe.mrJson.sha).toBe(probe.testedCommit);

      const refreshPromise = page.waitForResponse((res) => res.url().includes('/refresh-merge-status'));
      await page.getByTestId('acceptance-refresh-all-mr-btn').click();
      const refreshRes = await refreshPromise;
      expect(refreshRes.status()).toBe(200);
      const refreshJson = await refreshRes.json();
      expect(Array.isArray(refreshJson.repositories)).toBe(true);
      expect(refreshJson.repositories.length).toBeGreaterThan(0);

      // 6. 模拟 24h 停服 -> 展示 STOPPED_EXPIRED -> 按原受测快照重启恢复 READY
      runBackendPython(`
from datetime import timedelta
from orchestrail_v2.api.app import app
from orchestrail_v2.persistence import models as m
with app.state.session_factory.begin() as db:
    lease = db.get(m.TestServiceLeaseRow, "${probe.leaseId}")
    lease.ready_at = lease.ready_at - timedelta(days=2)
    lease.expires_at = lease.expires_at - timedelta(days=2)
`);
      runWorkerTick(1);
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await page.locator('[data-task-tab="acceptance"]').click();
      await expect(page.getByTestId('lease-state-stopped-expired')).toBeVisible();

      const restartPromise = page.waitForResponse((res) =>
        res.url().includes('/acceptance-service/restart'),
      );
      await page.getByTestId('restart-original-service-btn').click();
      const restartRes = await restartPromise;
      expect(restartRes.status()).toBe(200);
      const restartJson = await restartRes.json();
      expect(restartJson.status).toBe('READY');
      await expect(page.getByTestId('lease-state-ready')).toBeVisible();

      // 7. 验收不通过退回原版修复 -> 全量复测重审 -> 再交付预检展示原 MR 四分支（UPDATE_OPEN_MR）-> 再交付
      await page.getByTestId('open-acceptance-reject-btn').click();
      await page.getByTestId('reject-repro-steps-input').fill('第 2 页输入订单号查询');
      await page.getByTestId('reject-expected-input').fill('paid');
      await page.getByTestId('reject-actual-input').fill('未显示 paid');
      await page.getByTestId('confirm-acceptance-reject-btn').click();
      await expect(page.getByTestId('task-write-notice')).toContainText(/决定已生效|命令已受理/);

      await advanceToPreflight();
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await page.locator('[data-task-tab="delivery"]').click();
      await page.getByTestId('rebuild-delivery-preflight-btn').click();
      await expect(page.getByTestId('previous-mr-branch-cards')).toBeVisible();
      await expect(page.locator('[data-branch-type="UPDATE_OPEN_MR"]').first()).toBeVisible();

      const reExecPromise = page.waitForResponse(
        (res) => res.url().includes('/deliveries/execute') && res.request().method() === 'POST',
      );
      await page.getByTestId('execute-real-delivery-btn').click();
      expect((await reExecPromise).status()).toBe(200);

      // 8. 验收通过结案 -> 核验 90d/365d 留存展示 -> 受控重开任务（含未合并旧 MR 依赖确认）
      await page.locator('[data-task-tab="acceptance"]').click();
      await expect(page.getByTestId('acceptance-pass-btn')).toBeEnabled();
      await page.getByTestId('acceptance-pass-btn').click();
      await expect(page.getByTestId('task-write-notice')).toContainText(/决定已生效|命令已受理/);

      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await expect(page.getByTestId('retention-policy-card')).toBeVisible();
      await expect(page.getByTestId('open-reopen-task-btn')).toBeVisible();
      await page.getByTestId('open-reopen-task-btn').click();
      await expect(page.getByTestId('reopen-task-modal')).toBeVisible();
      await page.getByTestId('reopen-unmerged-ack-checkbox').check();
      await page.getByTestId('reopen-reason-input').fill('真实试点结案后按原版重开验证');

      const reopenPromise = page.waitForResponse((res) => res.url().includes('/reopen'));
      await page.getByTestId('confirm-reopen-task-btn').click();
      expect((await reopenPromise).status()).toBe(200);
      await expect(page.getByTestId('task-write-notice')).toContainText('已重开任务');
      expect(pageErrors).toEqual([]);
      expect(consoleErrors).toEqual([]);
    } finally {
      await ctx.close();
    }
  });

  test('管理中心 6 项 GET /v2/admin/infra-readiness 含第 6 项 ai_executor 脱敏探针且零密钥泄露', async ({
    browser,
  }) => {
    test.skip(!HAS_WAVE3_PILOT, '当前后端不含 Wave 3A pilot.py，跳过 6 项探针 live 核验');
    const opsCtx = await browser.newContext();
    const opsPage = await opsCtx.newPage();
    const pageErrors: string[] = [];
    const consoleErrors: string[] = [];
    opsPage.on('pageerror', (e) => pageErrors.push(String(e)));

    try {
      await opsPage.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=admin`);
      await opsPage.locator('[data-cookie-login="ops"]').click();
      await expect(opsPage.getByTestId('view-admin')).toBeVisible();
      opsPage.on('console', (m) => {
        if (m.type() === 'error') consoleErrors.push(m.text());
      });
      await opsPage.locator('[data-capability-tab="infra"]').click();

      await expect(opsPage.getByTestId('infra-readiness-table')).toBeVisible();
      for (const key of ['gitlab', 'docker', 'minio', 'temporal', 'oidc', 'ai_executor']) {
        await expect(opsPage.getByTestId(`infra-probe-row-${key}`)).toBeVisible();
      }
      await expect(opsPage.getByTestId('infra-probe-status-ai_executor')).toHaveAttribute(
        'data-status',
        /^(READY|NOT_CONFIGURED|DEGRADED|UNREACHABLE)$/,
      );
      await expect(opsPage.getByTestId('infra-probe-row-ai_executor')).toContainText(
        /DETERMINISTIC|OPENAI_COMPAT|CLI_AGENT|HYBRID/,
      );

      const panelText = await opsPage.getByTestId('admin-infra-readiness-panel').innerText();
      const html = await opsPage.content();
      for (const content of [panelText, html]) {
        expect(content).not.toMatch(/\bsk-(?:ant-|proj-|live-)?[A-Za-z0-9_-]{12,}/i);
        expect(content).not.toMatch(/\bglpat-[A-Za-z0-9_-]{6,}/i);
        expect(content).not.toMatch(/\bBearer\s+[A-Za-z0-9._~+/=-]{12,}/i);
      }
      expect(pageErrors).toEqual([]);
      expect(consoleErrors).toEqual([]);
    } finally {
      await opsCtx.close();
    }
  });
});
