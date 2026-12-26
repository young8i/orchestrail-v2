import type { ReactNode } from 'react';
import { DeliveryIcon, LockIcon, ShieldAlertIcon, WifiOffIcon } from './Icons';

export type GuardBannerVariant =
  | 'disconnected'
  | 'revoked'
  | 'forbidden'
  | 'simulation'
  | 'real_delivery'
  | 'partial'
  | 'readonly'
  | 'error';

export interface GuardBannerProps {
  variant: GuardBannerVariant;
  title: string;
  description: string;
  code?: string;
  action?: ReactNode;
  testId?: string;
}

function resolveToneClass(
  variant: GuardBannerVariant,
): 'danger' | 'warn' | 'sim' | 'real' | 'info' {
  switch (variant) {
    case 'revoked':
    case 'forbidden':
    case 'error':
      return 'danger';
    case 'disconnected':
    case 'partial':
      return 'warn';
    case 'simulation':
      return 'sim';
    case 'real_delivery':
      return 'real';
    case 'readonly':
    default:
      return 'info';
  }
}

export function GuardBanner({
  variant,
  title,
  description,
  code,
  action,
  testId,
}: GuardBannerProps) {
  const tone = resolveToneClass(variant);
  const role = tone === 'danger' || variant === 'disconnected' ? 'alert' : 'status';

  return (
    <div
      className={`guard-banner ${tone}`}
      role={role}
      aria-live={role === 'alert' ? 'assertive' : 'polite'}
      data-testid={testId ?? `guard-banner-${variant}`}
    >
      <div className="guard-content">
        <span className="guard-icon">
          {variant === 'disconnected' ? (
            <WifiOffIcon size={16} />
          ) : variant === 'real_delivery' ? (
            <DeliveryIcon size={16} />
          ) : variant === 'readonly' ? (
            <LockIcon size={16} />
          ) : (
            <ShieldAlertIcon size={16} />
          )}
        </span>
        <div style={{ minWidth: 0 }}>
          <div className="guard-title">
            {title}
            {code ? (
              <span className="code-chip" style={{ marginLeft: 8 }}>
                {code}
              </span>
            ) : null}
          </div>
          <p className="guard-desc">{description}</p>
        </div>
      </div>
      {action ? <div className="guard-actions">{action}</div> : null}
    </div>
  );
}
