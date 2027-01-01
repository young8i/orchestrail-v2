import { useEffect, useReducer } from 'react';
import type {
  AdminProjectDetail,
  AdminProjectSummary,
  LastVerifyStatus,
  Step1VerifyReport,
} from '../../api/projectOnboardingTypes';
import { isProtectedProject } from './onboardingHelpers';

const VALIDITY_MS = 24 * 60 * 60 * 1000;
type Project = AdminProjectSummary | AdminProjectDetail;

function coversAllRepos(detail: AdminProjectDetail, report: Step1VerifyReport) {
  const results = new Map(report.repositories.map((repo) => [repo.repo_key, repo]));
  if (!detail.repo_count || detail.repos.length !== detail.repo_count ||
      results.size !== detail.repo_count || results.size !== report.repositories.length) return false;
  return detail.repos.every((repo) => {
    const result = results.get(repo.repo_key);
    return (
      result?.status === 'PASS' &&
      result.project_path === repo.project_path &&
      result.target_branch === repo.target_branch &&
      result.checks.length === 6 &&
      new Set(result.checks.map((check) => check.check_code)).size === 6 &&
      result.checks.every((check) => check.status === 'PASS')
    );
  });
}

function verifyStatus(project: Project, now: number): LastVerifyStatus | 'EXPIRED' {
  if (project.last_verify_status !== 'PASS') return project.last_verify_status;
  const verifiedAt = Date.parse(project.last_verify_at ?? '');
  if (!Number.isFinite(verifiedAt) || verifiedAt > now || project.onboarding_status === 'DRAFT') {
    return 'UNVERIFIED';
  }
  if (now - verifiedAt > VALIDITY_MS) return 'EXPIRED';
  // List summaries omit reports. Recheck the detail before every enable request.
  if (!('repos' in project)) return 'PASS';
  // A name edit carries the server's verification forward without rewriting the historical report.
  const { last_verify_config_version: verifiedVersion, last_step1_report: report } = project;
  if (verifiedVersion !== undefined && verifiedVersion !== project.config_version) return 'UNVERIFIED';
  if (
    !report || report.project_id !== project.project_id ||
    !Number.isInteger(report.config_version) || report.config_version < 1 ||
    report.config_version > project.config_version || Date.parse(report.verified_at) !== verifiedAt ||
    report.remote_writes !== 0
  ) return 'UNVERIFIED';
  if (report.overall_status !== 'PASS') return 'FAIL';
  return report.can_enable_simulation === true && coversAllRepos(project, report) ? 'PASS' : 'UNVERIFIED';
}

export function projectVerification(project: Project, canManage: boolean, now: number) {
  const status = verifyStatus(project, now);
  const writable = canManage && !isProtectedProject(project) && project.onboarding_status !== 'REVOKED' &&
    !('repos' in project && (project.read_only || project.readonly));
  const canEnable = writable && status === 'PASS' &&
    (project.onboarding_status === 'VERIFIED' || project.onboarding_status === 'DISABLED');
  return { status, writable, canEnable };
}

// Refresh both controls together when a verification ages out, even if the page stays open.
export function useVerificationTime(items: AdminProjectSummary[]) {
  const [, refresh] = useReducer((tick: number) => tick + 1, 0);
  const now = Date.now();
  let next = Infinity;
  for (const item of items) {
    if (item.last_verify_status !== 'PASS' || !item.last_verify_at) continue;
    const at = Date.parse(item.last_verify_at);
    if (at <= now && now - at <= VALIDITY_MS) next = Math.min(next, at + VALIDITY_MS + 1);
  }
  useEffect(() => {
    if (!Number.isFinite(next)) return;
    const timer = setTimeout(refresh, next - Date.now());
    return () => clearTimeout(timer);
  }, [next]);
  return now;
}
