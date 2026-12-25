import type { TimelineEvent } from '../api/types';

export interface TaskTimelinePanelProps {
  timeline: TimelineEvent[];
}

export function TaskTimelinePanel({ timeline }: TaskTimelinePanelProps) {
  return (
    <section className="flat-section stack-12" data-testid="task-timeline">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <h2 className="section-title">任务时间线（单调 task_sequence 续传）</h2>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          Last-Event-ID:{' '}
          {timeline.length > 0 ? `#${timeline[timeline.length - 1]!.task_sequence}` : '—'}
        </span>
      </div>
      {timeline.length === 0 ? (
        <div className="empty-state">暂无时间线事件记录。</div>
      ) : (
        <div className="timeline">
          {timeline.map((ev) => (
            <div key={`${ev.id}-${ev.task_sequence}`} className="tl-item">
              <div className="tl-time">
                <div>#{ev.task_sequence}</div>
                <div>{ev.occurred_at}</div>
              </div>
              <div>
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 8,
                    flexWrap: 'wrap',
                    marginBottom: 2,
                  }}
                >
                  <span className="badge badge-neutral">{ev.tag}</span>
                  <span className="code-chip">{ev.run_id}</span>
                  <strong>{ev.title}</strong>
                </div>
                <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{ev.detail}</div>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
