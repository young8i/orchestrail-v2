import { execFileSync, spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { expect, test } from '@playwright/test';

const BACKEND_PORT = 18123;
const FRONTEND_PORT = 14174;
const REPO_ROOT = path.resolve(process.cwd(), '..');
const TMP_DIR = fs.mkdtempSync(path.join(os.tmpdir(), `orchestrail-live-${process.pid}-`));
const TMP_DB = path.join(TMP_DIR, 'live-e2e.db');

let backendProc: ChildProcess | null = null;
let viteProc: ChildProcess | null = null;

function backendEnv(): NodeJS.ProcessEnv {
  return {
    ...process.env,
    ORCHESTRAIL_ENV: 'dev',
    ORCHESTRAIL_ALLOW_SANDBOX_AUTH: 'true',
    ORCHESTRAIL_DATABASE_URL: `sqlite:///${TMP_DB}`,
  };
}

async function waitForHttp(url: string, timeoutMs = 20_000) {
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
    {
      cwd: REPO_ROOT,
      env: backendEnv(),
      stdio: 'ignore',
      detached: true,
    },
  );
}

function runOutboxPlanner(): void {
  execFileSync('uv', ['run', 'python', '-m', 'orchestrail_v2.api.outbox'], {
    cwd: REPO_ROOT,
    env: backendEnv(),
    stdio: 'pipe',
  });
}

function startVite(): ChildProcess {
  return spawn(
    'npx',
    ['vite', '--host', '127.0.0.1', '--port', String(FRONTEND_PORT), '--strictPort'],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        VITE_API_TARGET: `http://127.0.0.1:${BACKEND_PORT}`,
      },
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

test.describe('真实本地后端集成 E2E（Wave 1 完整写流/Outbox 规划/强绑定确认 + 双会话撤权 + 断连重连恢复）', () => {
  test.beforeAll(async () => {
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

  test('完整 Wave 1 真实写流：Cookie 登录 wang → 创建草稿提单 → 提交准入 → outbox 生成方案 → 强绑定 PLAN_CONFIRM 确认', async ({
    browser,
  }) => {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();

    try {
      // 1. Cookie 登录 wang
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/`);
      await expect(page.getByTestId('unauthenticated-view')).toBeVisible();
      await page.locator('[data-cookie-login="wang"]').click();
      await expect(page.getByTestId('view-workbench')).toBeVisible();

      // 2. 创建草稿提单
      await page.getByTestId('new-task-btn').click();
      await expect(page.getByTestId('view-task-composer')).toBeVisible();
      await page.getByTestId('composer-title-input').fill('Wave2 Live 联调精确查询订单');
      await page
        .getByTestId('composer-goal-input')
        .fill('在 mall-core 中支持完整订单号精确过滤并保留清空重置分页行为');
      await page.getByTestId('ac-title-0').fill('完整订单号精确命中');
      await page.getByTestId('ac-expected-0').fill('输入完整订单号后列表仅展示唯一匹配订单');
      await page.getByTestId('save-draft-btn').click();
      await expect(page.getByTestId('draft-saved-banner')).toContainText('草稿已保存（');

      const receiptText = await page.getByTestId('draft-saved-banner').innerText();
      const taskIdMatch = receiptText.match(/草稿已保存（([A-Za-z0-9_-]+)\s*·/);
      expect(taskIdMatch, '应从保存回执中提取真实任务号').not.toBeNull();
      const createdTaskId = taskIdMatch![1]!;

      // 3. 提交准入进入只读规划
      await page.getByTestId('submit-initial-revision-btn').click();
      await expect(page.getByTestId('view-task-detail')).toBeVisible();
      await expect(page.getByTestId('task-write-notice')).toContainText('已受理准入并进入只读规划');

      // 4. 运行真实 python -m orchestrail_v2.api.outbox 生成方案与 PLAN_CONFIRM 待办
      runOutboxPlanner();

      // 5. 刷新详情页核对生成方案并执行强绑定 PLAN_CONFIRM 确认
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await expect(page.getByTestId('view-task-detail')).toBeVisible();
      await expect(page.getByTestId('sse-status-badge')).toContainText('实时事件流已同步');
      await expect(page.getByTestId('decision-card')).toContainText('方案');

      const primaryBtn = page.locator('[data-decision-action="primary"]');
      await expect(primaryBtn).toBeEnabled();
      await primaryBtn.click();

      await expect(page.getByTestId('task-write-notice')).toContainText(/命令已受理|决定已生效/);
      await expect(page.getByTestId('decision-card')).toContainText('当前无待提交决策');
    } finally {
      await ctx.close();
    }
  });

  test('双会话 Cookie 登录：ops 实时撤权 -> wang 收到 SSE permission_invalidated 即刻清空正文并 403', async ({
    browser,
  }) => {
    const wangCtx = await browser.newContext();
    const opsCtx = await browser.newContext();
    const wangPage = await wangCtx.newPage();
    const opsPage = await opsCtx.newPage();

    try {
      // 1. wang 通过同源 Cookie 登录并打开 TASK-1024
      await wangPage.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=TASK-1024`);
      await expect(wangPage.getByTestId('unauthenticated-view')).toBeVisible();
      await wangPage.locator('[data-cookie-login="wang"]').click();
      await expect(wangPage.getByTestId('view-task-detail')).toBeVisible();
      await expect(wangPage.getByTestId('sse-status-badge')).toContainText('实时事件流已同步');

      // 2. ops 在独立浏览器会话 Cookie 登录并调用真实 /v2/_sandbox/access 撤销 wang 权限
      await opsPage.goto(`http://127.0.0.1:${FRONTEND_PORT}/`);
      await opsPage.locator('[data-cookie-login="ops"]').click();
      await expect(opsPage.getByTestId('cookie-session-badge')).toContainText(/ops|运维/i);

      const revokeStatus = await opsPage.evaluate(async () => {
        const res = await fetch('/v2/_sandbox/access', {
          method: 'POST',
          credentials: 'include',
          headers: {
            'Content-Type': 'application/json',
            'Idempotency-Key': `e2e-revoke-${Date.now()}`,
          },
          body: JSON.stringify({
            user_id: 'wang',
            task_id: 'TASK-1024',
            can_read_material: false,
            revoked: true,
            revoke_reason: 'E2E 实时撤权演练',
          }),
        });
        return res.status;
      });
      expect(revokeStatus).toBe(200);

      // 3. wang 页面即时通过 SSE 收到 permission_invalidated 并遮蔽正文、禁用提交
      await expect(wangPage.getByTestId('revoked-placeholder-view')).toBeVisible();
      await expect(wangPage.getByTestId('decision-card')).toHaveCount(0);

      // 4. 直接请求接口验证 403 PERMISSION_REVOKED
      const directCheck = await wangPage.evaluate(async () => {
        const res = await fetch('/v2/tasks/TASK-1024', { credentials: 'include' });
        const body = await res.json();
        return { status: res.status, code: body?.error?.code };
      });
      expect(directCheck).toEqual({ status: 403, code: 'PERMISSION_REVOKED' });

      // 5. 恢复权限，验证 wang 重核可恢复
      const restoreStatus = await opsPage.evaluate(async () => {
        const res = await fetch('/v2/_sandbox/access', {
          method: 'POST',
          credentials: 'include',
          headers: {
            'Content-Type': 'application/json',
            'Idempotency-Key': `e2e-restore-${Date.now()}`,
          },
          body: JSON.stringify({
            user_id: 'wang',
            task_id: 'TASK-1024',
            can_read_material: true,
            revoked: false,
          }),
        });
        return res.status;
      });
      expect(restoreStatus).toBe(200);

      await wangPage.getByRole('button', { name: '恢复权限后重新核验' }).click();
      await expect(wangPage.getByTestId('view-task-detail')).toBeVisible();
    } finally {
      await wangCtx.close();
      await opsCtx.close();
    }
  });

  test('真实后端断连 SSE 断线保护（「连接已断开 · 待同步」+ 禁提交）与重启后端后自动重连恢复', async ({
    browser,
  }) => {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();

    try {
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=TASK-1024`);
      await page.locator('[data-cookie-login="wang"]').click();
      await expect(page.getByTestId('view-task-detail')).toBeVisible();
      await expect(page.getByTestId('sse-status-badge')).toContainText('实时事件流已同步');

      // 真实停止后端进程触发 SSE 断连
      await stopProcess(backendProc);
      backendProc = null;

      await expect(page.getByTestId('sse-disconnect-banner')).toBeVisible();
      await expect(page.getByTestId('sse-disconnect-banner')).toContainText('连接已断开 · 待同步');
      await expect(page.locator('[data-decision-action="primary"]')).toBeDisabled();

      // 重启后端进程 -> 触发自动重连或立即重连同步并解除断线保护
      backendProc = startBackend();
      await waitForHttp(`http://127.0.0.1:${BACKEND_PORT}/v2/health`);

      await expect(page.getByTestId('sse-disconnect-banner')).toHaveCount(0, { timeout: 15_000 });
      await expect(page.getByTestId('sse-status-badge')).toContainText('实时事件流已同步');
    } finally {
      await ctx.close();
    }
  });
});
