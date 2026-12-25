import type { SVGProps } from 'react';

type IconProps = SVGProps<SVGSVGElement> & { size?: number };

const base = (size: number) => ({
  width: size,
  height: size,
  viewBox: '0 0 16 16',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.5,
  strokeLinecap: 'square' as const,
  strokeLinejoin: 'miter' as const,
  'aria-hidden': true as const,
});

export function BrandIcon({ size = 14, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <rect x="2" y="2" width="5" height="5" />
      <rect x="9" y="2" width="5" height="5" />
      <rect x="2" y="9" width="5" height="5" />
      <path d="M9 11.5H14M11.5 9V14" />
    </svg>
  );
}

export function WorkbenchIcon({ size = 16, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <rect x="2" y="2" width="5" height="5" />
      <rect x="9" y="2" width="5" height="5" />
      <rect x="2" y="9" width="12" height="5" />
    </svg>
  );
}

export function TaskIcon({ size = 16, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <path d="M3 3h10v10H3z" />
      <path d="M5.5 6.5h5M5.5 9.5h3.5" />
    </svg>
  );
}

export function DeliveryIcon({ size = 16, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <path d="M4 3v10M4 10c0-2 8-2 8-5V3" />
      <circle cx="4" cy="3" r="1.5" />
      <circle cx="12" cy="3" r="1.5" />
      <circle cx="4" cy="13" r="1.5" />
    </svg>
  );
}

export function ProjectIcon({ size = 16, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <path d="M2 4h5l1.5 2H14v7H2z" />
    </svg>
  );
}

export function AdminIcon({ size = 16, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <path d="M8 2l5 2v4c0 3.2-2.2 5.2-5 6-2.8-.8-5-2.8-5-6V4l5-2z" />
    </svg>
  );
}

export function MenuIcon({ size = 16, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <path d="M2 4h12M2 8h12M2 12h12" />
    </svg>
  );
}

export function ShieldAlertIcon({ size = 16, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <path d="M8 2l5 2v4c0 3-2.1 5-5 6-2.9-1-5-3-5-6V4l5-2z" />
      <path d="M8 5.5v3M8 10.75v.5" />
    </svg>
  );
}

export function WifiOffIcon({ size = 16, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <path d="M2 2l12 12" />
      <path d="M4.5 6.5A6.5 6.5 0 0 1 13 7.5" />
      <path d="M6.5 9.5a3.5 3.5 0 0 1 3.5 0" />
      <path d="M8 12.25v.5" />
    </svg>
  );
}

export function LockIcon({ size = 14, ...props }: IconProps) {
  return (
    <svg {...base(size)} {...props}>
      <rect x="3.5" y="7" width="9" height="6.5" />
      <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" />
    </svg>
  );
}
