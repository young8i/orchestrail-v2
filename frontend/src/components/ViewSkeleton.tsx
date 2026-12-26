export interface ViewSkeletonProps {
  variant?: 'page' | 'panel' | 'modal';
  label?: string;
}

/**
 * 轻量 Suspense 过渡骨架组件（对齐 docs/design/DESIGN.md v0.1 视觉令牌）：
 * - 使用中性基底面块（--bg-focus / --bg-subtle）与 1px 极淡结构线，避免布局抖动；
 * - 尊重系统 prefers-reduced-motion: reduce。
 */
export function ViewSkeleton({
  variant = 'page',
  label = '正在按需加载视图模块...',
}: ViewSkeletonProps) {
  if (variant === 'modal') {
    return (
      <div
        className="view-skeleton view-skeleton-modal"
        role="status"
        aria-live="polite"
        aria-label={label}
        data-testid="view-skeleton-modal"
      >
        <div className="skeleton-bar skeleton-title" />
        <div className="skeleton-bar skeleton-line" />
        <div className="skeleton-bar skeleton-line short" />
      </div>
    );
  }

  if (variant === 'panel') {
    return (
      <div
        className="view-skeleton view-skeleton-panel stack-12"
        role="status"
        aria-live="polite"
        aria-label={label}
        data-testid="view-skeleton-panel"
      >
        <div className="skeleton-bar skeleton-subtitle" />
        <div className="skeleton-bar skeleton-line" />
        <div className="skeleton-bar skeleton-line short" />
      </div>
    );
  }

  return (
    <div
      className="view-skeleton view-skeleton-page stack-16"
      role="status"
      aria-live="polite"
      aria-label={label}
      data-testid="view-skeleton-page"
    >
      <div className="skeleton-head">
        <div className="skeleton-bar skeleton-title" />
        <div className="skeleton-bar skeleton-chip" />
      </div>
      <div className="skeleton-card stack-12">
        <div className="skeleton-bar skeleton-subtitle" />
        <div className="skeleton-bar skeleton-line" />
        <div className="skeleton-bar skeleton-line" />
        <div className="skeleton-bar skeleton-line short" />
      </div>
      <div className="skeleton-card stack-12">
        <div className="skeleton-bar skeleton-subtitle" />
        <div className="skeleton-bar skeleton-line" />
        <div className="skeleton-bar skeleton-line short" />
      </div>
    </div>
  );
}

export default ViewSkeleton;
