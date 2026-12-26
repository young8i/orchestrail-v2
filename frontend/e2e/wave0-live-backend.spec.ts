import { execFileSync, spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { expect, test } from '@playwright/test';

const BACKEND_PORT = 18123;
const FRONTEND_PORT = 14174;
const REPO_ROOT = path.resolve(process.cwd(), '..');
const BACKEND_DIR = process.env.LIVE_BACKEND_DIR
  ? path.resolve(process.env.LIVE_BACKEND_DIR)
  : REPO_ROOT;
const HAS_WAVE2_WORKER = fs.existsSync(
  path.join(BACKEND_DIR, 'src/orchestrail_v2/api/worker.py'),
);
const TMP_DIR = fs.mkdtempSync(path.join(os.tmpdir(), `orchestrail-live-${process.pid}-`));
const TMP_DB = path.join(TMP_DIR, 'live-e2e.db');
const TMP_LAB = path.join(TMP_DIR, 'lab');

let backendProc: ChildProcess | null = null;
let viteProc: ChildProcess | null = null;

function backendEnv(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    ORCHESTRAIL_ENV: 'dev',
    ORCHESTRAIL_ALLOW_SANDBOX_AUTH: 'true',
    ORCHESTRAIL_DATABASE_URL: `sqlite:///${TMP_DB}`,
  };
  if (HAS_WAVE2_WORKER) {
    env.ORCHESTRAIL_EXECUTION = 'true';
    env.ORCHESTRAIL_LAB = TMP_LAB;
  }
  delete env.ORCHESTRAIL_MINIO;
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
    {
      cwd: BACKEND_DIR,
      env: backendEnv(),
      stdio: 'ignore',
      detached: true,
    },
  );
}

function runWorkerTick(rounds = 1): void {
  const moduleName = HAS_WAVE2_WORKER ? 'orchestrail_v2.api.worker' : 'orchestrail_v2.api.outbox';
  const args = HAS_WAVE2_WORKER
    ? ['run', 'python', '-m', moduleName, '--once']
    : ['run', 'python', '-m', moduleName];
  for (let i = 0; i < rounds; i += 1) {
    execFileSync('uv', args, {
      cwd: BACKEND_DIR,
      env: backendEnv(),
      stdio: 'pipe',
    });
  }
}

function runBackendPython(code: string): string {
  return execFileSync('uv', ['run', 'python', '-c', code], {
    cwd: BACKEND_DIR,
    env: backendEnv(),
    encoding: 'utf8',
  }).trim();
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

test.describe('真实本地后端集成 E2E（Wave 2 全链路模拟交付 + /preview 代理 + 运维/安全治理 + 双会话撤权/断连恢复）', () => {
  test.beforeAll(async () => {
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

  test('完整受控研发主链路：提单/规划/方案确认 → 逐仓授权/受控执行 → 测修报告与同源 /preview → 独立审查 → 交付预检与零写入模拟交付', async ({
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

      // 2. 创建草稿提单并提交准入
      await page.getByTestId('new-task-btn').click();
      await expect(page.getByTestId('view-task-composer')).toBeVisible();
      await page.getByTestId('composer-title-input').fill('订单状态显示 paid');
      await page.getByTestId('composer-goal-input').fill('显示 paid');
      await page.getByTestId('ac-title-0').fill('查看订单状态');
      await page.getByTestId('ac-expected-0').fill('paid');
      await page.getByTestId('save-draft-btn').click();
      await expect(page.getByTestId('draft-saved-banner')).toContainText('草稿已保存（');

      const receiptText = await page.getByTestId('draft-saved-banner').innerText();
      const taskIdMatch = receiptText.match(/草稿已保存（([A-Za-z0-9_-]+)\s*·/);
      expect(taskIdMatch, '应从保存回执提取真实任务号').not.toBeNull();
      const createdTaskId = taskIdMatch![1]!;

      await page.getByTestId('submit-initial-revision-btn').click();
      await expect(page.getByTestId('view-task-detail')).toBeVisible();
      await expect(page.getByTestId('task-write-notice')).toContainText('已受理准入并进入只读规划');

      // 3. 运行真实规划执行器生成方案并强绑定 PLAN_CONFIRM 确认
      runWorkerTick(1);
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await expect(page.getByTestId('view-task-detail')).toBeVisible();
      await expect(page.getByTestId('sse-status-badge')).toContainText('实时事件流已同步');

      const primaryBtn = page.locator('[data-decision-action="primary"]');
      await expect(primaryBtn).toBeEnabled();
      await primaryBtn.click();
      await expect(page.getByTestId('task-write-notice')).toContainText(/命令已受理|决定已生效/);

      if (!HAS_WAVE2_WORKER) {
        await expect(page.getByTestId('decision-card')).toContainText('当前无待提交决策');
        return;
      }

      // 4. Wave 2 后端：推进至执行态并在页面提交逐仓写授权 (/repo-write-grants)
      runWorkerTick(1);
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await page.locator('[data-task-tab="verify"]').click();
      await expect(page.getByTestId('repo-write-grants-panel')).toBeVisible();
      await page.getByTestId('repo-grant-reason-input').fill('Wave 2 浏览器联调逐仓授权');
      await page.getByTestId('submit-repo-write-grants-btn').click();
      await expect(page.getByTestId('task-write-notice')).toContainText('已提交本版本逐仓写授权');

      // 5. 推进受控开发、隔离测试与独立审查直至 PREFLIGHT
      for (let step = 0; step < 6; step += 1) {
        runWorkerTick(1);
        const stage = await page.evaluate(async (tid) => {
          const res = await fetch(`/v2/tasks/${tid}/execution`, { credentials: 'include' });
          const body = await res.json();
          return body?.stage ?? '';
        }, createdTaskId);
        if (stage === 'PREFLIGHT') break;
      }

      // 6. 核验测修报告、同源 Vite /preview/{lease_id}/* 代理与独立审查结果
      await page.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${createdTaskId}`);
      await page.locator('[data-task-tab="verify"]').click();
      await expect(page.getByTestId('test-rounds-section')).toBeVisible();
      await expect(page.getByTestId('independent-review-panel')).toBeVisible();
      await expect(page.getByTestId('review-verdict-badge')).toContainText('PASS');

      const previewHref = await page.getByTestId('test-preview-link').getAttribute('href');
      expect(previewHref).toMatch(/^\/preview\/.+\//);
      const previewProbe = await page.evaluate(async (href) => {
        const htmlRes = await fetch(href, { credentials: 'include' });
        const apiRes = await fetch(`${href}api/order`, { credentials: 'include' });
        return {
          htmlStatus: htmlRes.status,
          apiStatus: apiRes.status,
          apiText: await apiRes.text(),
        };
      }, previewHref!);
      expect(previewProbe.htmlStatus).toBe(200);
      expect(previewProbe.apiStatus).toBe(200);
      expect(previewProbe.apiText).toContain('paid');

      // 7. 交付预检（rebuild 传 expected_state_version 获取真实 decision_id）+ 零远端写入模拟交付
      await page.locator('[data-task-tab="delivery"]').click();
      await expect(page.getByTestId('simulation-isolation-banner')).toContainText('模拟交付');
      await page.getByTestId('rebuild-delivery-preflight-btn').click();
      await expect(page.getByTestId('preflight-result-box')).toBeVisible();
      await expect(page.getByTestId('execute-simulation-delivery-btn')).toBeEnabled();

      const simPromise = page.waitForResponse(
        (res) => res.url().includes('/deliveries/simulate') && res.request().method() === 'POST',
      );
      await page.getByTestId('execute-simulation-delivery-btn').click();
      const simRes = await simPromise;
      expect(simRes.status()).toBe(200);
      const simJson = await simRes.json();
      expect(simJson.mode).toBe('SIMULATION');
      expect(simJson.real_remote_writes).toBe(0);
      expect(simJson.can_enter_acceptance).toBe(false);
      expect(simJson.counts_as_success).toBe(false);
      await expect(page.getByTestId('simulation-delivery-result')).toContainText('real_remote_writes = 0');
    } finally {
      await ctx.close();
    }
  });

  test('Wave 2 运维安全停写留据与独立安全员隔离原件复查（真实队列 + ?copy=true PNG + 无下载 + 离页清内存）', async ({
    browser,
  }) => {
    test.skip(!HAS_WAVE2_WORKER, 'Wave 1 后端未启用执行面，跳过 Wave 2 治理联调');
    const wangCtx = await browser.newContext();
    const opsCtx = await browser.newContext();
    const secCtx = await browser.newContext();
    const wangPage = await wangCtx.newPage();
    const opsPage = await opsCtx.newPage();
    const secPage = await secCtx.newPage();

    try {
      // 1. wang 创建任务并推进至运行态 -> 模拟节点失联并取消进入 STOP_VERIFICATION_PENDING
      await wangPage.goto(`http://127.0.0.1:${FRONTEND_PORT}/`);
      await wangPage.locator('[data-cookie-login="wang"]').click();
      await expect(wangPage.getByTestId('view-workbench')).toBeVisible();

      const { taskId, runId } = await wangPage.evaluate(async () => {
        const post = async (url: string, body: unknown) => {
          const res = await fetch(url, {
            method: 'POST',
            credentials: 'include',
            headers: {
              'Content-Type': 'application/json',
              'Idempotency-Key': `live-gov-${Date.now()}-${Math.random().toString(16).slice(2)}`,
            },
            body: JSON.stringify(body),
          });
          return res.json();
        };
        const created = await post('/v2/tasks', {
          project_id: 'mall-core',
          title: '失联核实与隔离复查演练',
          goal: '显示 paid',
        });
        const started = await post(`/v2/tasks/${created.task_id}/revisions`, {
          expected_state_version: created.state_version,
          mode: 'SUBMIT_INITIAL',
          delivery_mode: 'SIMULATION',
          goal: '显示 paid',
          acceptance_criteria: [{ id: 'paid', title: '查看订单状态', expected: 'paid' }],
        });
        return { taskId: created.task_id as string, runId: started.run_id as string };
      });

      runWorkerTick(1);
      const detailJson = await wangPage.evaluate(async (tid) => {
        const res = await fetch(`/v2/tasks/${tid}`, { credentials: 'include' });
        return res.json();
      }, taskId);
      const dec = detailJson.open_decisions[0];
      const plan = detailJson.plan_versions[detailJson.plan_versions.length - 1];
      await wangPage.evaluate(
        async ({ tid, decId, sv, tv, binding }) => {
          await fetch(`/v2/decisions/${decId}/resolve`, {
            method: 'POST',
            credentials: 'include',
            headers: {
              'Content-Type': 'application/json',
              'Idempotency-Key': `live-plan-${Date.now()}`,
            },
            body: JSON.stringify({
              expected_state_version: sv,
              expected_todo_version: tv,
              action: 'CONFIRM',
              payload: binding,
            }),
          });
          return tid;
        },
        {
          tid: taskId,
          decId: dec.id,
          sv: detailJson.task.state_version,
          tv: dec.todo_version,
          binding: {
            plan_version_id: plan.plan_version_id,
            testcase_digest: plan.testcase_digest,
            confirmed_repos: plan.confirmed_repos,
            repo_baselines: plan.repo_baselines,
          },
        },
      );
      runWorkerTick(1);

      // 令节点心跳超时 + 写入真实隔离原件与脱敏 PNG 副本到双桶
      const seededArtifactId = runBackendPython(`
import base64
from datetime import datetime, timedelta, timezone
from orchestrail_v2.api.app import app
from orchestrail_v2.api import engine as e, lab
from orchestrail_v2.persistence import models as m

png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
now = datetime.now(timezone.utc)
with app.state.session_factory.begin() as db:
    node = db.get(m.Node, e.NODE)
    node.heartbeat = node.heartbeat - timedelta(hours=1)
    task = db.get(m.TaskRow, "${taskId}")
    raw_bytes = b"LIVE-SECRET-PHONE-13800138000"
    q_key = "a" * 32
    c_key = "b" * 32
    lab.blob("evidence-quarantine", q_key, raw_bytes)
    lab.blob("evidence-clean", c_key, png)
    raw = m.ArtifactRow(
        id="ART-LIVE-QUAR-01",
        org_id=task.org_id,
        task_id=task.id,
        revision_id=task.current_revision_id,
        run_id="${runId}",
        kind="SCREENSHOT_RAW",
        title="实测敏感原件",
        step_id="step-live-a2",
        tested_commits_hash="sha256:livehash",
        sanitization_status="QUARANTINED",
        storage_bucket="evidence-quarantine",
        object_key=q_key,
        sha256=lab.digest(raw_bytes),
        user_access_until=now + timedelta(days=90),
        audit_retain_until=now + timedelta(days=365),
        summary="原件已隔离",
        evidence_missing_reason="检测到明文手机号",
    )
    copy = m.ArtifactRow(
        id="ART-LIVE-CLEAN-01",
        org_id=task.org_id,
        task_id=task.id,
        revision_id=task.current_revision_id,
        run_id="${runId}",
        kind="SCREENSHOT_CLEAN",
        title="实测脱敏副本",
        step_id="step-live-a2",
        tested_commits_hash="sha256:livehash",
        sanitization_status="CLEAN",
        storage_bucket="evidence-clean",
        object_key=c_key,
        sha256=lab.digest(png),
        user_access_until=now + timedelta(days=90),
        audit_retain_until=now + timedelta(days=365),
        summary="已脱敏替换副本",
    )
    db.add(raw)
    db.add(copy)
print(raw.id)
`);
      expect(seededArtifactId).toBe('ART-LIVE-QUAR-01');

      // wang 发起取消 -> 节点失联触发 STOP_VERIFICATION_PENDING
      await wangPage.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=${taskId}`);
      await wangPage.locator('[data-task-tab="verify"]').click();
      await wangPage.getByTestId('exec-op-reason-input').fill('节点失联尝试取消');
      await wangPage.getByTestId('exec-cancel-btn').click();
      await expect(wangPage.getByTestId('exec-state-node-lost')).toBeVisible();

      // 2. ops 登录管理中心 -> 看到真实 lost_runs 并二次确认提交 safe-stop-verify
      await opsPage.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=admin`);
      await opsPage.locator('[data-cookie-login="ops"]').click();
      await expect(opsPage.getByTestId('view-admin')).toBeVisible();
      await opsPage.locator('[data-capability-tab="ops"]').click();
      await expect(opsPage.getByTestId(`select-lost-run-${runId}`)).toBeVisible();
      await opsPage.getByTestId(`select-lost-run-${runId}`).click();
      await opsPage.getByTestId('ops-no-external-write-checkbox').check();
      await opsPage.getByTestId('ops-evidence-ref-input').fill('ops://live-inc-01');
      await opsPage.getByTestId('ops-verification-note-input').fill('已核实容器停止且无外部写入');
      await opsPage.getByTestId('open-safe-stop-confirm-btn').click();
      await opsPage.getByTestId('confirm-safe-stop-submit-btn').click();
      await expect(opsPage.getByTestId('admin-write-notice')).toContainText('已提交失联节点安全停止留据');

      // 3. security 独立安全员登录管理中心 -> 真实队列 -> ?copy=true PNG -> 无下载导出 -> 切走清内存 -> 复查放行
      await secPage.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=admin`);
      await secPage.locator('[data-cookie-login="security"]').click();
      await expect(secPage.getByTestId('view-admin')).toBeVisible();
      await secPage.locator('[data-capability-tab="audit"]').click();
      await expect(secPage.getByTestId('select-quarantine-ART-LIVE-QUAR-01')).toBeVisible();
      await secPage.getByTestId('select-quarantine-ART-LIVE-QUAR-01').click();
      await expect(secPage.getByTestId('quarantine-restricted-content')).toContainText(
        'LIVE-SECRET-PHONE-13800138000',
      );
      await expect(secPage.getByTestId('quarantine-copy-png-img')).toBeVisible();
      await expect(secPage.getByTestId('quarantine-no-store-badge')).toContainText('no-store');
      expect(await secPage.locator('a[download]').count()).toBe(0);
      expect(await secPage.getByRole('button', { name: /下载|导出|download|export/i }).count()).toBe(0);

      // 切走页签再切回 -> 原件内存立即清空
      await secPage.locator('[data-capability-tab="ops"]').click();
      await secPage.locator('[data-capability-tab="audit"]').click();
      await expect(secPage.getByTestId('quarantine-restricted-content')).toHaveCount(0);

      // 重新载入并提交复查放行
      await secPage.getByTestId('select-quarantine-ART-LIVE-QUAR-01').click();
      await expect(secPage.getByTestId('quarantine-replacement-id')).toHaveText('ART-LIVE-CLEAN-01');
      await secPage.getByTestId('quarantine-review-note-input').fill('已核对脱敏 PNG 副本，放行');
      await secPage.getByTestId('quarantine-verify-pass-btn').click();
      await expect(secPage.getByTestId('admin-write-notice')).toContainText('隔离原件补采副本复查放行');
    } finally {
      await wangCtx.close();
      await opsCtx.close();
      await secCtx.close();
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
      await wangPage.goto(`http://127.0.0.1:${FRONTEND_PORT}/?view=task&task=TASK-1024`);
      await expect(wangPage.getByTestId('unauthenticated-view')).toBeVisible();
      await wangPage.locator('[data-cookie-login="wang"]').click();
      await expect(wangPage.getByTestId('view-task-detail')).toBeVisible();
      await expect(wangPage.getByTestId('sse-status-badge')).toContainText('实时事件流已同步');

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

      await expect(wangPage.getByTestId('revoked-placeholder-view')).toBeVisible();
      await expect(wangPage.getByTestId('decision-card')).toHaveCount(0);

      const directCheck = await wangPage.evaluate(async () => {
        const res = await fetch('/v2/tasks/TASK-1024', { credentials: 'include' });
        const body = await res.json();
        return { status: res.status, code: body?.error?.code };
      });
      expect(directCheck).toEqual({ status: 403, code: 'PERMISSION_REVOKED' });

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

      await stopProcess(backendProc);
      backendProc = null;

      await expect(page.getByTestId('sse-disconnect-banner')).toBeVisible();
      await expect(page.getByTestId('sse-disconnect-banner')).toContainText('连接已断开 · 待同步');
      await expect(page.locator('[data-decision-action="primary"]')).toBeDisabled();

      backendProc = startBackend();
      await waitForHttp(`http://127.0.0.1:${BACKEND_PORT}/v2/health`);

      await expect(page.getByTestId('sse-disconnect-banner')).toHaveCount(0, { timeout: 15_000 });
      await expect(page.getByTestId('sse-status-badge')).toContainText('实时事件流已同步');
    } finally {
      await ctx.close();
    }
  });
});
