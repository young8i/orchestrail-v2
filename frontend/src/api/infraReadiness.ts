import { redactNodeAndBrowserText } from './executionNodeTypes';

export type InfraProbeKey =
  | 'gitlab'
  | 'docker'
  | 'minio'
  | 'temporal'
  | 'oidc'
  | 'ai_executor'
  | 'execution_node'
  | 'browser_runner';

export type InfraProbeStatus = 'READY' | 'NOT_CONFIGURED' | 'DEGRADED' | 'UNREACHABLE';

export interface SanitizedInfraProbeItem {
  key: InfraProbeKey;
  label: string;
  status: InfraProbeStatus;
  mode: string;
  checked_at: string | null;
  summary: string;
}

export interface InfraReadinessSnapshot {
  overall_status: InfraProbeStatus;
  mode: string;
  checked_at: string | null;
  summary: string;
  /** 向后兼容：旧 6 项后端返回 6 项，新 7+1 后端返回全量 8 项 */
  components: SanitizedInfraProbeItem[];
  /** 始终为完整 7+1（8 项）矩阵，旧后端缺失的 7、8 项降级为 NOT_CONFIGURED */
  all_components: SanitizedInfraProbeItem[];
  ready_count: number;
  total_count: number;
  has_extended_probes: boolean;
}

export type AdminInfraReadinessResult =
  | { available: true; data: InfraReadinessSnapshot }
  | { available: false; reason: 'NOT_ENABLED' };

export const CANONICAL_INFRA_PROBES: ReadonlyArray<{ key: InfraProbeKey; label: string }> = [
  { key: 'gitlab', label: '内部 GitLab（受控推送与 MR）' },
  { key: 'docker', label: 'Docker 守护进程（容器隔离与重启）' },
  { key: 'minio', label: 'RustFS / MinIO 双桶存储（clean / quarantine）' },
  { key: 'temporal', label: 'Temporal 工作流调度引擎' },
  { key: 'oidc', label: '企业 / 设备确认 OIDC 身份提供方' },
  { key: 'ai_executor', label: 'AI 执行器（规划 / 改码 / 独立审查）' },
];

export const EXTENDED_INFRA_PROBES: ReadonlyArray<{ key: InfraProbeKey; label: string }> = [
  { key: 'execution_node', label: '独立执行节点集群（注册 / 心跳 / 槽位）' },
  { key: 'browser_runner', label: '浏览器自测驱动（Playwright / Ego Lite）' },
];

export const ALL_INFRA_PROBES: ReadonlyArray<{ key: InfraProbeKey; label: string }> = [
  ...CANONICAL_INFRA_PROBES,
  ...EXTENDED_INFRA_PROBES,
];

/**
 * 兜底脱敏清洗：即使后端误拼接 API Key、Token、Cookie、私有路径或 DSN 密码片段，前端一律替换为脱敏占位。
 */
export function redactSensitiveText(input: unknown, fallback = '—'): string {
  return redactNodeAndBrowserText(input, fallback, 220);
}

function normalizeProbeStatus(raw: unknown): InfraProbeStatus {
  if (typeof raw !== 'string') return 'NOT_CONFIGURED';
  const upper = raw.trim().toUpperCase();
  if (upper === 'READY' || upper === 'OK' || upper === 'HEALTHY') return 'READY';
  if (upper === 'DEGRADED' || upper === 'WARN' || upper === 'PARTIAL') return 'DEGRADED';
  if (
    upper === 'UNREACHABLE' ||
    upper === 'UNAVAILABLE' ||
    upper === 'ERROR' ||
    upper === 'DOWN' ||
    upper === 'FAILED'
  ) {
    return 'UNREACHABLE';
  }
  return 'NOT_CONFIGURED';
}

function deriveOverallStatus(items: SanitizedInfraProbeItem[]): InfraProbeStatus {
  if (items.some((item) => item.status === 'UNREACHABLE')) return 'UNREACHABLE';
  if (items.some((item) => item.status === 'DEGRADED')) return 'DEGRADED';
  if (items.every((item) => item.status === 'READY')) return 'READY';
  if (items.some((item) => item.status === 'READY')) return 'DEGRADED';
  return 'NOT_CONFIGURED';
}

function extractRawComponentMap(raw: Record<string, unknown>): Map<InfraProbeKey, Record<string, unknown>> {
  const map = new Map<InfraProbeKey, Record<string, unknown>>();
  const source = raw.components ?? raw.probes ?? raw.services ?? raw.items;
  const allKeys = new Set<string>(ALL_INFRA_PROBES.map((p) => p.key));

  if (Array.isArray(source)) {
    for (const entry of source) {
      if (!entry || typeof entry !== 'object') continue;
      const rec = entry as Record<string, unknown>;
      const rawKey = String(rec.key ?? rec.name ?? rec.component ?? '').trim().toLowerCase();
      if (allKeys.has(rawKey)) {
        map.set(rawKey as InfraProbeKey, rec);
      }
    }
    return map;
  }

  if (source && typeof source === 'object') {
    for (const [k, v] of Object.entries(source as Record<string, unknown>)) {
      const normalized = k.trim().toLowerCase();
      if (allKeys.has(normalized) && v && typeof v === 'object') {
        map.set(normalized as InfraProbeKey, v as Record<string, unknown>);
      }
    }
  }

  for (const probe of ALL_INFRA_PROBES) {
    if (!map.has(probe.key) && raw[probe.key] && typeof raw[probe.key] === 'object') {
      map.set(probe.key, raw[probe.key] as Record<string, unknown>);
    }
  }
  return map;
}

function buildProbeItem(
  spec: { key: InfraProbeKey; label: string },
  rec: Record<string, unknown> | undefined,
  topCheckedAt: string | null,
): SanitizedInfraProbeItem {
  const isExtended = spec.key === 'execution_node' || spec.key === 'browser_runner';
  const status = rec ? normalizeProbeStatus(rec.status) : 'NOT_CONFIGURED';
  const mode = rec
    ? redactSensitiveText(rec.mode, '未声明')
    : spec.key === 'ai_executor' || isExtended
      ? '未上报'
      : '未配置';
  const checkedAt =
    rec && typeof rec.checked_at === 'string' && rec.checked_at.trim()
      ? rec.checked_at.trim()
      : topCheckedAt;
  const summary = rec
    ? redactSensitiveText(rec.summary ?? rec.message, '未返回附加说明')
    : spec.key === 'ai_executor'
      ? '当前控制面未上报 AI 执行器探针'
      : isExtended
        ? '当前控制面未上报该项探针'
        : '当前环境未配置该组件探针';
  return {
    key: spec.key,
    label: spec.label,
    status,
    mode,
    checked_at: checkedAt,
    summary,
  };
}

/**
 * 严格白名单提取基础设施就绪度载荷（支持 7+1 全量探针与旧 6 项后端优雅降级），
 * 物理丢弃任何 token/secret/password/dsn/cookie 等非白名单字段。
 */
export function sanitizeInfraReadinessPayload(rawPayload: unknown): InfraReadinessSnapshot {
  const root =
    rawPayload && typeof rawPayload === 'object' ? (rawPayload as Record<string, unknown>) : {};
  const topCheckedAt =
    typeof root.checked_at === 'string' && root.checked_at.trim() ? root.checked_at.trim() : null;
  const compMap = extractRawComponentMap(root);

  const coreComponents = CANONICAL_INFRA_PROBES.map((spec) =>
    buildProbeItem(spec, compMap.get(spec.key), topCheckedAt),
  );
  const extendedComponents = EXTENDED_INFRA_PROBES.map((spec) =>
    buildProbeItem(spec, compMap.get(spec.key), topCheckedAt),
  );
  const hasExtendedProbes = compMap.has('execution_node') || compMap.has('browser_runner');
  const allComponents = [...coreComponents, ...extendedComponents];
  const components = hasExtendedProbes ? allComponents : coreComponents;

  const overallStatus =
    typeof root.overall_status === 'string'
      ? normalizeProbeStatus(root.overall_status)
      : typeof root.status === 'string'
        ? normalizeProbeStatus(root.status)
        : deriveOverallStatus(components);

  const readyCount = allComponents.filter((c) => c.status === 'READY').length;

  return {
    overall_status: overallStatus,
    mode: redactSensitiveText(root.mode, 'PILOT'),
    checked_at: topCheckedAt,
    summary: redactSensitiveText(
      root.summary,
      hasExtendedProbes
        ? '已汇总 7+1 全栈基础设施与执行节点脱敏探测结果'
        : '已汇总试点基础设施脱敏探测结果',
    ),
    components,
    all_components: allComponents,
    ready_count: readyCount,
    total_count: allComponents.length,
    has_extended_probes: hasExtendedProbes,
  };
}
