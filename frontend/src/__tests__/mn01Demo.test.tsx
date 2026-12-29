import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { TaskComposerView } from '../views/TaskComposerView';

const workspace = vi.hoisted(() => ({
  health: { mn01_demo_direct: false },
  authSession: { actor: null },
  isConnectionLocked: false,
  registerDirtyGuard: vi.fn(),
  writeActions: {
    createTaskDraft: vi.fn().mockResolvedValue({ task_id: 'demo', state_version: 1 }),
    submitRevision: vi.fn().mockResolvedValue({ state_version: 2 }),
  },
  openTask: vi.fn(),
}));
vi.mock('../state/workspaceStore', () => ({ useWorkspace: () => workspace }));

describe('mn01 试点专用入口', () => {
  it.each([false, true])('uses the server mode signal (%s)', async (enabled) => {
    const headers = new Headers({ 'Content-Type': 'application/json' });
    if (enabled) headers.set('X-Orchestrail-Demo', 'mn01-direct-197');
    const fetchImpl = vi.fn(async () => new Response('{}', { headers }));
    const client = new ReadOnlyApiClient({ authClient: new DefaultAuthClient({ fetchImpl }), fetchImpl });
    workspace.health.mn01_demo_direct = (await client.getHealth()).mn01_demo_direct === true;
    render(<TaskComposerView />);
    if (!enabled) {
      expect(screen.queryByTestId('mn01-demo-template')).not.toBeInTheDocument();
      expect(screen.getByTestId('composer-goal-input')).toHaveValue('');
      return;
    }
    expect(screen.getByTestId('mn01-demo-template')).toHaveTextContent('未启用沙箱/出站代理隔离');
    expect(screen.queryByTestId('composer-goal-input')).not.toBeInTheDocument();
    expect(workspace.writeActions.createTaskDraft).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: /提交并进入只读规划/ }));
    await waitFor(() => expect(workspace.openTask).toHaveBeenCalledOnce());
    const fixed = {
      goal: '仅将 order-api 和 shop-web 的 pending 改为 paid',
      acceptance_criteria: [{ id: 'A1', title: '双仓状态一致', expected: 'paid' }],
    };
    expect(workspace.writeActions.createTaskDraft).toHaveBeenCalledWith(expect.objectContaining({
      ...fixed, project_id: 'mall-core', title: '双仓合成验证', primary_source: null, extra_sources: [],
    }));
    expect(workspace.writeActions.submitRevision).toHaveBeenCalledWith('demo', {
      ...fixed, mode: 'SUBMIT_INITIAL', delivery_mode: 'SIMULATION', expected_state_version: 1,
    });
  });
});
