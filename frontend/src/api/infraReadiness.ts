export type InfraProbeKey = 'gitlab' | 'docker' | 'minio' | 'temporal' | 'oidc';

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
  components: SanitizedInfraProbeItem[];
}

export type AdminInfraReadinessResult =
  | { available: true; data: InfraReadinessSnapshot }
  | { available: false; reason: 'NOT_ENABLED' };

export const CANONICAL_INFRA_PROBES: ReadonlyArray<{ key: InfraProbeKey; label: string }> = [
  { key: 'gitlab', label: '内部 GitLab（受控推送与 MR）' },
  { key: 'docker', label: 'Docker 守护进程（容器隔离与重启）' },
  { key: 'minio', label: 'MinIO 双桶存储（clean / quarantine）' },
  { key: 'temporal', label: 'Temporal 工作流引擎' },
  { key: 'oidc', label: '企业 OIDC 身份提供方' },
];

const SECRET_PATTERNS: ReadonlyArray<RegExp> = [
  /glpat-[A-Za-z0-9_-]{6,}/gi,
  /Bearer\s+[A-Za-z0-9._~+/=-]{6,}/gi,
  /Basic\s+[A-Za-z0-9+/=]{6,}/gi,
  /([a-z][a-z0-9+.-]*:\/\/[^/\s:@]+):([^/\s@]+)@/gi,
  /\b(password|passwd|pwd|secret|client_secret|secret_key|access_key|api_key|token|private_key|dsn)\s*[:=]\s*([^\s,;]+)/gi,
];

/**
 * 兜底脱敏清洗：即使后端误拼接凭据或 DSN 密码片段，前端渲染层一律替换为 [已脱敏]。
 */
export function redactSensitiveText(input: unknown, fallback = '—'): string {
  if (typeof input !== 'string') return fallback;
  let text = input.replace(/[\r\n\t]+/g, ' ').trim();
  if (!text) return fallback;
  text = text.replace(SECRET_PATTERNS[0]!, '[已脱敏]');
  text = text.replace(SECRET_PATTERNS[1]!, 'Bearer [已脱敏]');
  text = text.replace(SECRET_PATTERNS[2]!, 'Basic [已脱敏]');
  text = text.replace(SECRET_PATTERNS[3]!, '$1:[已脱敏]@');
  text = text.replace(SECRET_PATTERNS[4]!, '$1=[已脱敏]');
  return text.slice(0, 220);
}

function normalizeProbeStatus(raw: unknown): InfraProbeStatus {
  if (typeof raw !== 'string') return 'NOT_CONFIGURED';
  const upper = raw.trim().toUpperCase();
  if (upper === 'READY' || upper === 'OK' || upper === 'HEALTHY') return 'READY';
  if (upper === 'DEGRADED' || upper === 'WARN' || upper === 'PARTIAL') return 'DEGRADED';
  if (upper === 'UNREACHABLE' || upper === 'ERROR' || upper === 'DOWN' || upper === 'FAILED') {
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
  const canonicalKeys = new Set<string>(CANONICAL_INFRA_PROBES.map((p) => p.key));

  if (Array.isArray(source)) {
    for (const entry of source) {
      if (!entry || typeof entry !== 'object') continue;
      const rec = entry as Record<string, unknown>;
      const rawKey = String(rec.key ?? rec.name ?? rec.component ?? '').trim().toLowerCase();
      if (canonicalKeys.has(rawKey)) {
        map.set(rawKey as InfraProbeKey, rec);
      }
    }
    return map;
  }

  if (source && typeof source === 'object') {
    for (const [k, v] of Object.entries(source as Record<string, unknown>)) {
      const normalized = k.trim().toLowerCase();
      if (canonicalKeys.has(normalized) && v && typeof v === 'object') {
        map.set(normalized as InfraProbeKey, v as Record<string, unknown>);
      }
    }
  }

  for (const probe of CANONICAL_INFRA_PROBES) {
    if (!map.has(probe.key) && raw[probe.key] && typeof raw[probe.key] === 'object') {
      map.set(probe.key, raw[probe.key] as Record<string, unknown>);
    }
  }
  return map;
}

/**
 * 严格白名单提取基础设施就绪度载荷，物理丢弃任何 token/secret/password/dsn 等非白名单字段。
 */
export function sanitizeInfraReadinessPayload(rawPayload: unknown): InfraReadinessSnapshot {
  const root =
    rawPayload && typeof rawPayload === 'object' ? (rawPayload as Record<string, unknown>) : {};
  const topCheckedAt = typeof root.checked_at === 'string' && root.checked_at.trim()
    ? root.checked_at.trim()
    : null;
  const compMap = extractRawComponentMap(root);

  const components: SanitizedInfraProbeItem[] = CANONICAL_INFRA_PROBES.map((spec) => {
    const rec = compMap.get(spec.key);
    const status = rec ? normalizeProbeStatus(rec.status) : 'NOT_CONFIGURED';
    const mode = rec ? redactSensitiveText(rec.mode, '未声明') : '未配置';
    const checkedAt =
      rec && typeof rec.checked_at === 'string' && rec.checked_at.trim()
        ? rec.checked_at.trim()
        : topCheckedAt;
    const summary = rec
      ? redactSensitiveText(rec.summary ?? rec.message, '未返回附加说明')
      : '当前环境未配置该组件探针';
    return {
      key: spec.key,
      label: spec.label,
      status,
      mode,
      checked_at: checkedAt,
      summary,
    };
  });

  const overallStatus =
    typeof root.overall_status === 'string'
      ? normalizeProbeStatus(root.overall_status)
      : typeof root.status === 'string'
        ? normalizeProbeStatus(root.status)
        : deriveOverallStatus(components);

  return {
    overall_status: overallStatus,
    mode: redactSensitiveText(root.mode, 'PILOT'),
    checked_at: topCheckedAt,
    summary: redactSensitiveText(root.summary, '已汇总 5 项试点基础设施脱敏探测结果'),
    components,
  };
}
