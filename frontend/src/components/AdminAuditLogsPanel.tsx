import { useCallback, useEffect, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import type { Pagination } from '../api/types';
import type { AdminAuditLogRecord } from '../api/writeTypes';
import { GuardBanner } from './GuardBanner';

export interface AdminAuditLogsPanelProps {
  canViewAuditLogs: boolean;
  apiClient: ReadOnlyApiClient;
}

const DEFAULT_PAGE_SIZE = 10;

/**
 * F-45 脱敏审计检索页（capabilities.can_view_audit_logs）：
 * - 按时间范围、操作人、事件类型、任务号筛选检索脱敏审计流水；
 * - 支持分页与详情展开查阅；
 * - 严格只读，无导出按钮、无隔离原件正文、无他人任务代办按钮。
 */
export function AdminAuditLogsPanel({
  canViewAuditLogs,
  apiClient,
}: AdminAuditLogsPanelProps) {
  const [taskId, setTaskId] = useState('');
  const [actorId, setActorId] = useState('');
  const [action, setAction] = useState('');
  const [fromTime, setFromTime] = useState('');
  const [toTime, setToTime] = useState('');
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [items, setItems] = useState<AdminAuditLogRecord[]>([]);
  const [pagination, setPagination] = useState<Pagination>({
    page: 1,
    page_size: DEFAULT_PAGE_SIZE,
    total: 0,
  });
  const [expandedOpId, setExpandedOpId] = useState<string | null>(null);

  const loadLogs = useCallback(
    async (overridePage?: number) => {
      if (!canViewAuditLogs) return;
      const targetPage = overridePage ?? page;
      setLoading(true);
      try {
        const res = await apiClient.getAdminAuditLogsPaged({
          task_id: taskId.trim() || undefined,
          actor_id: actorId.trim() || undefined,
          action: action.trim() || undefined,
          from_time: fromTime.trim() || undefined,
          to_time: toTime.trim() || undefined,
          page: targetPage,
          page_size: DEFAULT_PAGE_SIZE,
        });
        setItems(res.items);
        setPagination(res.pagination);
      } catch {
        setItems([]);
      } finally {
        setLoading(false);
      }
    },
    [action, actorId, apiClient, canViewAuditLogs, fromTime, page, taskId, toTime],
  );

  useEffect(() => {
    void loadLogs(page);
  }, [canViewAuditLogs, page]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!canViewAuditLogs) {
    return (
      <GuardBanner
        variant="forbidden"
        code="ROLE_FORBIDDEN"
        title="缺少脱敏审计台账检索权限"
        description="仅获授 AUDITOR 或 PLATFORM_ADMIN 专项角色（can_view_audit_logs）可检索脱敏审计流水。"
      />
    );
  }

  const totalPages = Math.max(1, Math.ceil(pagination.total / Math.max(1, pagination.page_size)));

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(1);
    void loadLogs(1);
  };

  const handleReset = () => {
    setTaskId('');
    setActorId('');
    setAction('');
    setFromTime('');
    setToTime('');
    setPage(1);
    setExpandedOpId(null);
    void apiClient
      .getAdminAuditLogsPaged({ page: 1, page_size: DEFAULT_PAGE_SIZE })
      .then((res) => {
        setItems(res.items);
        setPagination(res.pagination);
      })
      .catch(() => setItems([]));
  };

  return (
    <section
      className="flat-section stack-12"
      data-testid="admin-audit-logs-panel"
      aria-label="脱敏审计流水检索"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div>
          <h2 className="section-title">脱敏审计流水检索（只读 · 无导出）</h2>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            GET /v2/admin/audit-logs · 仅记录脱敏摘要与操作元数据，绝不含隔离原件正文
          </div>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          共 {pagination.total} 条
        </span>
      </div>

      <form
        className="focus-panel stack-12"
        onSubmit={handleSearch}
        data-testid="audit-filter-form"
      >
        <div className="form-row-4">
          <div className="stack-8">
            <label htmlFor="audit-task-id" className="field-label">
              任务号
            </label>
            <input
              id="audit-task-id"
              className="input mono"
              data-testid="audit-filter-task"
              value={taskId}
              onChange={(e) => setTaskId(e.target.value)}
              placeholder="TASK-1024"
            />
          </div>
          <div className="stack-8">
            <label htmlFor="audit-actor-id" className="field-label">
              操作人 ID
            </label>
            <input
              id="audit-actor-id"
              className="input mono"
              data-testid="audit-filter-actor"
              value={actorId}
              onChange={(e) => setActorId(e.target.value)}
              placeholder="wang / ops / sec"
            />
          </div>
          <div className="stack-8">
            <label htmlFor="audit-action-type" className="field-label">
              事件类型
            </label>
            <input
              id="audit-action-type"
              className="input mono"
              data-testid="audit-filter-action"
              value={action}
              onChange={(e) => setAction(e.target.value)}
              placeholder="PLAN_CONFIRM / SAFE_STOP_VERIFY"
            />
          </div>
          <div className="stack-8">
            <label htmlFor="audit-from-time" className="field-label">
              起始时间（ISO UTC）
            </label>
            <input
              id="audit-from-time"
              className="input mono"
              data-testid="audit-filter-from"
              value={fromTime}
              onChange={(e) => setFromTime(e.target.value)}
              placeholder="2026-12-25T00:00:00Z"
            />
          </div>
        </div>

        <div className="search-toolbar">
          <input
            aria-label="截止时间（ISO UTC）"
            className="input mono"
            style={{ maxWidth: 260 }}
            data-testid="audit-filter-to"
            value={toTime}
            onChange={(e) => setToTime(e.target.value)}
            placeholder="截止时间 2026-12-27T00:00:00Z"
          />
          <button
            type="submit"
            className="btn btn-primary btn-sm"
            data-testid="audit-search-btn"
            disabled={loading}
          >
            {loading ? '检索中...' : '检索审计流水'}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="audit-reset-btn"
            onClick={handleReset}
          >
            重置筛选
          </button>
        </div>
      </form>

      {items.length === 0 ? (
        <div className="empty-state">当前筛选条件下无脱敏审计流水记录。</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>时间（UTC）</th>
                <th>操作 ID</th>
                <th>操作人</th>
                <th>事件类型</th>
                <th>任务 / 项目</th>
                <th>详情</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => {
                const isExpanded = expandedOpId === row.operation_id;
                return (
                  <tr key={row.operation_id} data-audit-row={row.operation_id}>
                    <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                      {row.created_at}
                    </td>
                    <td className="mono">{row.operation_id}</td>
                    <td className="mono">{row.actor_id}</td>
                    <td>
                      <span className="code-chip">{row.action}</span>
                    </td>
                    <td className="mono">
                      {row.task_id ?? '—'}
                      {row.project_id ? ` · ${row.project_id}` : ''}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-subtle btn-sm"
                        data-testid={`audit-expand-${row.operation_id}`}
                        aria-expanded={isExpanded}
                        onClick={() =>
                          setExpandedOpId(isExpanded ? null : row.operation_id)
                        }
                      >
                        {isExpanded ? '收起详情' : '查阅详情'}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* 展开的脱敏审计详情抽屉卡片 */}
      {expandedOpId ? (() => {
        const selected = items.find((i) => i.operation_id === expandedOpId);
        if (!selected) return null;
        return (
          <div
            className="focus-panel bar-accent stack-8"
            data-testid="audit-detail-drawer"
            aria-label="脱敏审计详情"
          >
            <div className="section-bar" style={{ marginBottom: 0 }}>
              <h3 className="subsection-title">
                审计记录详情 · <span className="mono">{selected.operation_id}</span>
              </h3>
              <button
                type="button"
                className="btn btn-subtle btn-sm"
                onClick={() => setExpandedOpId(null)}
              >
                关闭详情
              </button>
            </div>
            <div className="kv-list">
              <div className="kv-k">操作主体</div>
              <div className="kv-v mono">{selected.actor_id}</div>
              <div className="kv-k">事件类型</div>
              <div className="kv-v mono">{selected.action}</div>
              <div className="kv-k">任务 / 项目</div>
              <div className="kv-v mono">
                {selected.task_id ?? '—'} · {selected.project_id ?? '—'}
              </div>
              <div className="kv-k">记录时间（UTC）</div>
              <div className="kv-v mono">{selected.created_at}</div>
              {selected.summary ? (
                <>
                  <div className="kv-k">脱敏摘要</div>
                  <div className="kv-v">{selected.summary}</div>
                </>
              ) : null}
            </div>
            {selected.details ? (
              <pre className="callout-strip mono" style={{ margin: 0, overflowX: 'auto', fontSize: 12 }}>
                {JSON.stringify(selected.details, null, 2)}
              </pre>
            ) : (
              <div className="callout-strip" style={{ fontSize: 12 }}>
                脱敏审计仅保留结构化操作元数据，不回显自由文本、原始参数或隔离原件。
              </div>
            )}
          </div>
        );
      })() : null}

      <div className="pagination-bar" data-testid="audit-pagination">
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          第 {pagination.page} / {totalPages} 页 · 共 {pagination.total} 条
        </span>
        <div style={{ display: 'flex', gap: 8 }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="audit-prev-page-btn"
            disabled={page <= 1 || loading}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
          >
            上一页
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="audit-next-page-btn"
            disabled={page >= totalPages || loading}
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
          >
            下一页
          </button>
        </div>
      </div>
    </section>
  );
}
