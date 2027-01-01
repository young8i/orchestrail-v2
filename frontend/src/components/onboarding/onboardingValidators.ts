import type { GitTransportPolicy } from '../../api/types';
import {
  APPROVED_R1_TOOLS,
  COMMAND_SLOT_LIMITS,
  parsePositiveInt,
  type WizardDraftState,
} from './onboardingHelpers';

export const DEMO_RESERVED_REPOS = new Set(['order-api', 'shop-web', 'mall-gateway']);
const SHELL_META_RE = /[\x00-\x1f;&|$<>#\x60]/;
const FORBIDDEN_FLAGS = new Set(['-c', '-e', '--eval', '--exec', '-m', '/c', '--command']);
const SHA256_HEX_RE = /^[0-9a-f]{64}$/;
const SLUG_RE = /^[a-z0-9][a-z0-9._-]{0,63}$/i;
const IPV4_STRICT_RE = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/;
const LOOPBACK_NAME = ['local', 'host'].join('');

function isLoopbackHost(host: string): boolean {
  return host === LOOPBACK_NAME || host.endsWith(`.${LOOPBACK_NAME}`);
}

function parseStrictIpv4(host: string): [number, number, number, number] | null {
  const m = IPV4_STRICT_RE.exec(host);
  if (!m) return null;
  const parts = [m[1]!, m[2]!, m[3]!, m[4]!];
  if (parts.some((p) => p.length > 1 && p.startsWith('0'))) return null;
  const nums = parts.map((p) => Number(p));
  if (nums.some((n) => n < 0 || n > 255)) return null;
  return [nums[0]!, nums[1]!, nums[2]!, nums[3]!];
}

export function validateOriginInput(
  policy: GitTransportPolicy,
  rawOrigin: string,
  allowedIntranetOrigins: string[],
  confirmRisk: boolean,
  caBundlePem: string,
): string | null {
  const origin = rawOrigin.trim();
  if (!origin) return '请填写目标 GitLab 远端原点地址（例如 https://gitlab.corp.internal 或 http://10.67.76.72:8888）。';
  let url: URL;
  try {
    url = new URL(origin);
  } catch {
    return '原点 URL 格式无效，请填写标准协议、主机与端口。';
  }
  if (url.username || url.password) return '原点地址严禁包含用户名或密码凭据。';
  if ((url.pathname && url.pathname !== '/') || url.search || url.hash) {
    return '原点地址仅保留协议与主机端口，仓库路径请在下方 project_path 填写。';
  }
  const host = url.hostname.toLowerCase();

  if (policy === 'CONTROLLED_INTRANET_HTTP') {
    if (url.protocol !== 'http:') return '受控内网 HTTP 模式必须以 http:// 开头。';
    const rawPortMatch = /^http:\/\/([^/:\s]+):(\d{1,5})\/?$/i.exec(origin);
    if (!rawPortMatch) {
      if (isLoopbackHost(host) || host.includes(':')) {
        return '受控内网 HTTP 禁止回环地址或 IPv6，仅允许 RFC1918 私网 IPv4 加显式端口。';
      }
      return '受控内网 HTTP 必须填写显式合法端口（1..65535），例如 http://10.67.76.72:8888。';
    }
    const portNum = Number(rawPortMatch[2]);
    if (!Number.isInteger(portNum) || portNum < 1 || portNum > 65535) {
      return '端口必须为 1..65535 范围内的合法整数。';
    }
    if (isLoopbackHost(host) || host.includes(':')) {
      return '受控内网 HTTP 禁止回环地址或 IPv6，仅允许 RFC1918 私网 IPv4 加显式端口。';
    }
    const octets = parseStrictIpv4(host);
    if (!octets) {
      return '受控内网 HTTP 禁止填写域名，必须为精确 RFC1918 私网 IPv4（10.x / 172.16-31.x / 192.168.x）加显式端口。';
    }
    const [a, b] = octets;
    if (a === 127) return '禁止回环地址（127.0.0.0/8），请填写目标内网私网 IPv4。';
    if (a === 169 && b === 254) return '禁止链路本地地址（169.254.0.0/16），请填写 RFC1918 私网 IPv4。';
    if (a === 0 || a >= 224) return '禁止未指定、组播或保留 IPv4 地址。';
    const isRfc1918 = a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
    if (!isRfc1918) {
      return '禁止公网 IP 使用明文 HTTP，仅允许 RFC1918 私网 IPv4（10.0.0.0/8、172.16.0.0/12、192.168.0.0/16）加显式端口。';
    }
    const normalized = `http://${host}:${portNum}`;
    if (allowedIntranetOrigins.length > 0 && !allowedIntranetOrigins.includes(normalized)) {
      return `服务端启用了运维附加收紧围栏，当前原点不在允许清单内（${allowedIntranetOrigins.join('、')}）。`;
    }
    if (!confirmRisk) return '选用受控内网 HTTP 时必须勾选明文风险二次确认。';
    return null;
  }

  if (url.protocol !== 'https:') return 'HTTPS 严格模式必须以 https:// 开头。';
  if (isLoopbackHost(host) || host === '::1' || host.startsWith('[::1]') || host.startsWith('fe80:')) {
    return 'HTTPS 严格模式禁止回环或链路本地地址。';
  }
  const octets = parseStrictIpv4(host);
  if (octets) {
    const [a, b] = octets;
    if (a === 127) return 'HTTPS 严格模式禁止回环地址（127.0.0.0/8）。';
    if (a === 169 && b === 254) return 'HTTPS 严格模式禁止链路本地地址（169.254.0.0/16）。';
    if (a === 0 || a >= 224) return 'HTTPS 严格模式禁止未指定或组播地址。';
  }
  if (caBundlePem.trim()) {
    if (/PRIVATE KEY/i.test(caBundlePem)) return 'CA 证书链严禁包含私钥（PRIVATE KEY）内容。';
    if (!caBundlePem.includes('BEGIN CERTIFICATE')) return 'CA 证书 PEM 必须包含标准 BEGIN CERTIFICATE 块。';
    if (new TextEncoder().encode(caBundlePem).length > 32 * 1024) return 'CA 证书 PEM 体积不得超过 32 KiB。';
  }
  return null;
}

export function validateProjectId(raw: string): string | null {
  const id = raw.trim();
  if (!id) return '请填写项目唯一标识（project_id）。';
  if (id.toLowerCase() === 'mall-core') return '禁止使用受保护演示项目标识 mall-core。';
  if (/^(demo-|mn01-pilot-)/i.test(id)) return '业务项目标识不得使用演示前缀（demo- / mn01-pilot-）。';
  if (!SLUG_RE.test(id)) return 'project_id 仅支持 1-64 位字母、数字、点、横线或下划线。';
  return null;
}

export function validateStep1(draft: WizardDraftState, allowedOrigins: string[]): string[] {
  const errs: string[] = [];
  const idErr = validateProjectId(draft.project_id);
  if (idErr) errs.push(idErr);
  if (!draft.name.trim()) errs.push('请填写项目显示名称。');
  if (!draft.policy_version.trim()) errs.push('请填写策略版本号（如 policy-v1.0）。');
  const originErr = validateOriginInput(
    draft.transport_policy,
    draft.origin,
    allowedOrigins,
    draft.confirm_intranet_http_risk,
    draft.ca_bundle_pem,
  );
  if (originErr) errs.push(originErr);
  if (draft.repos.length === 0 || draft.repos.length > 16) errs.push('仓库数量须在 1..16 个之间。');
  if (!draft.repos.some((r) => r.repo_role === 'MODIFIABLE')) errs.push('至少须包含 1 个可修改（MODIFIABLE）仓库。');
  const seenKeys = new Set<string>();
  for (const repo of draft.repos) {
    const key = repo.repo_key.trim();
    if (!key || !SLUG_RE.test(key)) errs.push(`仓库标识「${key || '空'}」格式不合法。`);
    else if (DEMO_RESERVED_REPOS.has(key.toLowerCase())) errs.push(`仓库标识 ${key} 为演示保留名，请更换。`);
    else if (seenKeys.has(key.toLowerCase())) errs.push(`存在重复的仓库标识：${key}。`);
    else seenKeys.add(key.toLowerCase());
    if (!repo.project_path.trim() || !repo.project_path.includes('/')) {
      errs.push(`仓库 ${key || '#'} 须填写完整 GitLab 路径（如 group/repo）。`);
    }
    if (!parsePositiveInt(repo.gitlab_project_id)) errs.push(`仓库 ${key || '#'} 的 gitlab_project_id 须为正整数。`);
    if (!repo.target_branch.trim()) errs.push(`仓库 ${key || '#'} 须填写目标分支。`);
    if (!repo.node_selector.trim()) errs.push(`仓库 ${key || '#'} 须选择执行节点。`);
  }
  return errs;
}

export function validateTokenValue(token: string, label: string): string | null {
  if (!token) return `请输入${label}。`;
  if (token.length < 16) return `${label}长度不得少于 16 位。`;
  if (/\s/.test(token)) return `${label}不得包含空白字符。`;
  if (!/^[\x21-\x7e]+$/.test(token)) return `${label}仅允许 ASCII 可打印字符。`;
  return null;
}

export function validateStep2(draft: WizardDraftState, mode: 'create' | 'edit'): string[] {
  const errs: string[] = [];
  const allTokens = new Set<string>();
  const nonSecretPool = [draft.project_id, draft.name, draft.origin, draft.change_reason].join(' ');
  if (mode === 'create') {
    for (const repo of draft.repos) {
      const tag = repo.repo_key || '仓库';
      const botId = parsePositiveInt(repo.bot_user_id);
      const delTokId = parsePositiveInt(repo.delivery_token_id);
      const obsId = parsePositiveInt(repo.observer_bot_id);
      const obsTokId = parsePositiveInt(repo.observer_token_id);
      if (!botId || !delTokId || !obsId || !obsTokId) {
        errs.push(`${tag} 的 4 项机器人与令牌数字 ID 均须为正整数。`);
      } else {
        if (botId === obsId) errs.push(`${tag} 的交付机器人 ID 与观察机器人 ID 必须互异。`);
        if (delTokId === obsTokId) errs.push(`${tag} 的交付令牌 ID 与观察令牌 ID 必须互异。`);
      }
      const dErr = validateTokenValue(repo.delivery_token, `${tag} 交付机器人令牌`);
      const oErr = validateTokenValue(repo.observer_token, `${tag} 观察机器人令牌`);
      if (dErr) errs.push(dErr);
      if (oErr) errs.push(oErr);
      if (repo.delivery_token && repo.observer_token && repo.delivery_token === repo.observer_token) {
        errs.push(`${tag} 的交付令牌与观察令牌严禁相同。`);
      }
      for (const tok of [repo.delivery_token, repo.observer_token]) {
        if (!tok) continue;
        if (allTokens.has(tok)) errs.push(`${tag} 存在重复使用的机器人令牌。`);
        allTokens.add(tok);
        if (tok.length >= 8 && nonSecretPool.includes(tok)) {
          errs.push(`${tag} 的令牌严禁出现在非凭据业务字段中。`);
        }
      }
    }
  }
  if (draft.member_bindings.length === 0) errs.push('至少须绑定 1 位实名成员。');
  const seenActors = new Set<string>();
  for (const m of draft.member_bindings) {
    const actor = m.actor_id.trim();
    if (!actor) errs.push('存在未选择账号的实名成员行。');
    else if (/^(demo-|mn01-pilot-)/i.test(actor)) errs.push(`禁止绑定演示账号：${actor}。`);
    else if (seenActors.has(actor)) errs.push(`实名成员重复：${actor}。`);
    else seenActors.add(actor);
    if ((m.project_role === 'DEVELOPER' || m.gitlab_user_id) && !parsePositiveInt(m.gitlab_user_id)) {
      errs.push(`成员 ${actor || '#'} 的 gitlab_user_id 须为正整数。`);
    }
  }
  return errs;
}

export function validateCommandArg(arg: string): string | null {
  if (!arg || arg.length > 1024) return '参数不可为空且长度 ≤ 1024。';
  if (SHELL_META_RE.test(arg)) return '参数禁止包含 shell 元字符（; & | $ < > # `）。';
  if (FORBIDDEN_FLAGS.has(arg) || arg.startsWith('--eval=') || arg.startsWith('--exec=')) {
    return `禁止危险解释器参数：${arg}。`;
  }
  if (arg.startsWith('/') || /^[a-zA-Z]:[\\/]/.test(arg) || arg.replace(/\\/g, '/').split('/').includes('..')) {
    return `参数禁止绝对路径或目录穿越（..）：${arg}。`;
  }
  return null;
}

export function validateStep3(draft: WizardDraftState): string[] {
  const errs: string[] = [];
  if (!draft.profile_version.trim()) errs.push('请填写 R1 命令配置版本号（如 cmd-v1）。');
  const modifiableRepos = draft.repos.filter((r) => r.repo_role === 'MODIFIABLE').map((r) => r.repo_key);
  const seenSlot = new Set<string>();
  for (const step of draft.steps) {
    const key = `${step.repo_key}:${step.slot}`;
    if (seenSlot.has(key)) errs.push(`重复的命令槽位：${key}。`);
    seenSlot.add(key);
    if (!(APPROVED_R1_TOOLS as readonly string[]).includes(step.tool)) errs.push(`${key} 工具不在 16 项受审白名单内。`);
    const maxSec = COMMAND_SLOT_LIMITS[step.slot] ?? 300;
    const sec = parsePositiveInt(step.timeout_seconds);
    if (step.timeout_seconds !== '' && (!sec || sec > maxSec)) errs.push(`${key} 超时秒数须为 1..${maxSec}。`);
    if (step.cwd.startsWith('/') || step.cwd.includes('\\') || step.cwd.split('/').includes('..')) {
      errs.push(`${key} 工作目录须为安全相对路径或 "."。`);
    }
    for (const a of step.args) {
      const aErr = validateCommandArg(a);
      if (aErr) errs.push(`${key}：${aErr}`);
    }
    const rfPaths = new Set<string>();
    for (const rf of step.reviewed_files) {
      const p = rf.path;
      const h = rf.sha256.trim();
      if (!p.trim() || p.startsWith('/') || p.includes('\\') || p.split('/').includes('..')) errs.push(`${key} 受审文件路径不合法：${p || '空'}。`);
      else if (rfPaths.has(p)) errs.push(`${key} 受审文件路径重复：${p}。`);
      else rfPaths.add(p);
      if (!SHA256_HEX_RE.test(h)) errs.push(`${key} 受审文件 ${p || '#'} 须填写 64 位小写十六进制 SHA-256。`);
    }
    if (['npm', 'yarn', 'pnpm'].includes(step.tool)) {
      if (!rfPaths.has('package.json')) errs.push(`${key} 使用 ${step.tool} 时须登记 package.json 的 SHA-256。`);
      if (['ci', 'install'].includes(step.args[0] ?? '') && !step.args.includes('--ignore-scripts')) {
        errs.push(`${key} 执行 ${step.tool} ${step.args[0]} 必须携带 --ignore-scripts。`);
      }
    }
    if (['mvn', 'maven'].includes(step.tool) && !rfPaths.has('pom.xml')) {
      errs.push(`${key} 使用 ${step.tool} 时须登记 pom.xml 的 SHA-256。`);
    }
    if (step.tool.startsWith('python') && (step.args[0] !== '-I' || !step.args[1] || !rfPaths.has(step.args[1]))) {
      errs.push(`${key} 使用 Python 须以 -I 开头并登记被执行脚本的 SHA-256。`);
    }
    if (['node', 'gradle', 'make', 'cargo', 'pytest', 'go', 'ruby', 'java'].includes(step.tool) && rfPaths.size === 0) {
      errs.push(`${key} 至少须登记 1 项受审文件 SHA-256。`);
    }
  }
  for (const rk of modifiableRepos) {
    if (!seenSlot.has(`${rk}:build`)) errs.push(`仓库 ${rk} 缺少必选 build 槽位。`);
    if (!seenSlot.has(`${rk}:unit_test`)) errs.push(`仓库 ${rk} 缺少必选 unit_test 槽位。`);
  }
  if (draft.preview_mode === 'MANAGED_PREVIEW') {
    for (const slot of ['preview_start', 'preview_healthcheck']) {
      if (draft.steps.filter((s) => s.slot === slot).length !== 1) errs.push(`受控预览模式须配置且仅配置一个 ${slot} 槽位。`);
    }
  }
  return errs;
}
