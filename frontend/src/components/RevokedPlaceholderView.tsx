import type { RevocationNotice } from '../api/types';
import { GuardBanner } from './GuardBanner';

export interface RevokedPlaceholderViewProps {
  notice: RevocationNotice;
  currentActorName: string;
  onBackToWorkbench: () => void;
  onRefresh: () => Promise<void>;
}

export function RevokedPlaceholderView({
  notice,
  currentActorName,
  onBackToWorkbench,
  onRefresh,
}: RevokedPlaceholderViewProps) {
  const isRevoked =
    notice.code === 'PERMISSION_REVOKED' || notice.code === 'PERMISSION_INVALIDATED';

  return (
    <div className="stack-24" data-testid="revoked-placeholder-view">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
            <span className="code-chip">{notice.taskId}</span>
            <span className="badge badge-danger">
              {isRevoked ? '权限已撤销 · 受限遮蔽' : '无权访问 · 拒绝代办'}
            </span>
          </div>
          <h1 className="page-title">
            {isRevoked
              ? '受限内容已即时隐藏：当前任务权限已变更或撤销'
              : '访问受限：当前账号无权查看或代办该任务'}
          </h1>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-primary btn-sm" onClick={onBackToWorkbench}>
            返回{currentActorName}的工作台
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void onRefresh()}>
            恢复权限后重新核验
          </button>
        </div>
      </div>

      <GuardBanner
        variant={isRevoked ? 'revoked' : 'forbidden'}
        title={
          isRevoked
            ? '检测到权限撤销，已清空页面内存并断开实时事件流'
            : '严格执行单人负责制，禁止越权查看与代办'
        }
        code={notice.code}
        description={notice.message}
      />

      <div className="focus-panel bar-danger stack-12">
        <h2 className="section-title">受限撤权占位说明</h2>
        <div className="kv-list">
          <div className="kv-k">受限任务</div>
          <div className="kv-v mono">{notice.taskId}</div>
          <div className="kv-k">触发通道</div>
          <div className="kv-v">
            {notice.source === 'sse'
              ? 'SSE 实时撤权通知（permission_invalidated）'
              : '服务端实时鉴权拦截（HTTP 403）'}
          </div>
          <div className="kv-k">触发时间</div>
          <div className="kv-v mono">{notice.occurredAt}</div>
          <div className="kv-k">安全处置</div>
          <div className="kv-v">
            已立即清空该任务在页面内存中的详情、验收材料、时间线与逐仓结果，已关闭 SSE 订阅且不再自动重试拉取敏感内容；本页不提供任何提交入口。
          </div>
          <div className="kv-k">合规恢复</div>
          <div className="kv-v">
            请在既有权限系统恢复访问权限后点击「恢复权限后重新核验」，由服务端重新签发实时视图。
          </div>
        </div>
      </div>
    </div>
  );
}
