import { useEffect, useRef, useState } from 'react';

export interface CountdownClockProps {
  /** 'approval' = 24h 交付批准有效期；'lease' = 24h 验收服务保留期（两者严格独立） */
  kind: 'approval' | 'lease';
  expiresAt?: string | null;
  remainingSeconds?: number | null;
  testId?: string;
}

const TWO_HOURS_SEC = 2 * 3600;

function formatDuration(totalSec: number): string {
  const clamped = Math.max(0, Math.floor(totalSec));
  const hrs = Math.floor(clamped / 3600);
  const mins = Math.floor((clamped % 3600) / 60);
  const secs = clamped % 60;
  return [hrs, mins, secs].map((n) => String(n).padStart(2, '0')).join(':');
}

function formatDeadline(iso?: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${mm}-${dd} ${hh}:${mi}`;
}

function computeInitialRemaining(
  expiresAt?: string | null,
  remainingSeconds?: number | null,
): number | null {
  if (typeof remainingSeconds === 'number' && Number.isFinite(remainingSeconds)) {
    return Math.max(0, Math.floor(remainingSeconds));
  }
  if (!expiresAt) return null;
  const ts = Date.parse(expiresAt);
  if (Number.isNaN(ts)) return null;
  return Math.max(0, Math.floor((ts - Date.now()) / 1000));
}

/**
 * 24h 独立双时钟组件（v2-3-ui-spec.md §5.1 & §6.2）：
 * - 强制等宽 + tabular-nums；
 * - 严格区分「交付批准有效期（24h）」与「验收服务保留期（24h）」；
 * - A11y：仅在跨越 <2h 或 00:00:00 关键阈值时通过 aria-live="polite" 播报一次，避免每秒打扰读屏器。
 */
export function CountdownClock({
  kind,
  expiresAt,
  remainingSeconds,
  testId,
}: CountdownClockProps) {
  const [secondsLeft, setSecondsLeft] = useState<number | null>(() =>
    computeInitialRemaining(expiresAt, remainingSeconds),
  );
  const [liveAnnouncement, setLiveAnnouncement] = useState('');
  const announcedStageRef = useRef<'ok' | 'warn' | 'expired' | null>(null);

  useEffect(() => {
    setSecondsLeft(computeInitialRemaining(expiresAt, remainingSeconds));
  }, [expiresAt, remainingSeconds]);

  useEffect(() => {
    if (secondsLeft === null || secondsLeft <= 0) return;
    const timer = setInterval(() => {
      setSecondsLeft((prev) => (prev !== null && prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [secondsLeft !== null && secondsLeft > 0]);

  useEffect(() => {
    if (secondsLeft === null) return;
    const stage: 'ok' | 'warn' | 'expired' =
      secondsLeft <= 0 ? 'expired' : secondsLeft < TWO_HOURS_SEC ? 'warn' : 'ok';
    if (announcedStageRef.current === stage) return;
    announcedStageRef.current = stage;
    if (stage === 'warn') {
      setLiveAnnouncement(
        kind === 'approval'
          ? '交付批准剩余时间不足 2 小时，请尽快核对执行或重新预检。'
          : '验收服务保留时间不足 2 小时，到期后仅停服不删除报告与 MR。',
      );
    } else if (stage === 'expired') {
      setLiveAnnouncement(
        kind === 'approval'
          ? '交付批准已超 24 小时失效，已锁定远端写入。'
          : '验收服务 24 小时保留期已到期停服，报告与 MR 完整保留。',
      );
    }
  }, [kind, secondsLeft]);

  if (secondsLeft === null) {
    return (
      <span className="clock-pill mono" data-testid={testId ?? `clock-${kind}`}>
        {kind === 'approval' ? '批准有效期 24h（待确认起算）' : '服务准备中（就绪后开始计 24 小时）'}
      </span>
    );
  }

  const isExpired = secondsLeft <= 0;
  const isWarning = !isExpired && secondsLeft < TWO_HOURS_SEC;
  const toneClass = isExpired
    ? kind === 'approval'
      ? 'clock-danger'
      : 'clock-warn'
    : isWarning
      ? 'clock-warn'
      : 'clock-ok';

  const deadlineText = formatDeadline(expiresAt);
  const label =
    kind === 'approval'
      ? isExpired
        ? '批准已失效（超 24h）'
        : `批准剩余 ${formatDuration(secondsLeft)}${deadlineText ? `（止于 ${deadlineText}）` : ''}`
      : isExpired
        ? '服务已到期停服（报告与 MR 保留）'
        : `服务保留剩余 ${formatDuration(secondsLeft)}（到期仅停服）`;

  return (
    <>
      <span
        className={`clock-pill mono ${toneClass}`}
        data-testid={testId ?? `clock-${kind}`}
        data-clock-kind={kind}
        data-clock-state={isExpired ? 'expired' : isWarning ? 'warn' : 'active'}
      >
        {label}
      </span>
      <span className="sr-only" aria-live="polite">
        {liveAnnouncement}
      </span>
    </>
  );
}
