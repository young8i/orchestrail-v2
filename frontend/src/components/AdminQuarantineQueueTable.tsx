import type { RestrictedArtifactItem } from '../api/wave2Types';

export interface AdminQuarantineQueueTableProps {
  queue: RestrictedArtifactItem[];
  queueLoading: boolean;
  loadingArtifact: boolean;
  onRefreshQueue: () => void;
  onSelectArtifact: (artifactId: string) => void;
}

export function AdminQuarantineQueueTable({
  queue,
  queueLoading,
  loadingArtifact,
  onRefreshQueue,
  onSelectArtifact,
}: AdminQuarantineQueueTableProps) {
  return (
    <div className="stack-8" data-testid="quarantine-queue-section">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <span className="field-label">服务端待复查隔离材料队列（{queue.length}）</span>
        <button
          type="button"
          className="btn btn-subtle btn-sm"
          data-testid="refresh-quarantine-queue-btn"
          disabled={queueLoading}
          onClick={onRefreshQueue}
        >
          {queueLoading ? '刷新队列中...' : '刷新待复查队列'}
        </button>
      </div>
      {queue.length > 0 ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>真实材料 ID</th>
                <th>关联任务</th>
                <th>步骤</th>
                <th>受测提交哈希</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {queue.map((item) => (
                <tr key={item.artifact_id} data-quarantine-queue-row={item.artifact_id}>
                  <td className="mono">
                    <strong>{item.artifact_id}</strong>
                  </td>
                  <td className="mono">{item.task_id}</td>
                  <td className="mono">{item.step_id}</td>
                  <td className="mono">{item.tested_commits_hash}</td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      data-testid={`select-quarantine-${item.artifact_id}`}
                      disabled={loadingArtifact}
                      onClick={() => onSelectArtifact(item.artifact_id)}
                    >
                      受限复查
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="callout-strip">当前项目暂无待复查隔离材料，可刷新队列或按真实材料 ID 查阅。</div>
      )}
    </div>
  );
}
