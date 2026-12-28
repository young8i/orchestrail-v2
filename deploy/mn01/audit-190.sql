-- Run with psql -X -qAt -v task=... -v start=... -v stop=... -f audit-190.sql
-- The caller supplies a pre-existing, read-only connection. No output of row values.
\set ON_ERROR_STOP on
\set VERBOSITY terse
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL statement_timeout = '4s';
SET LOCAL lock_timeout = '500ms';
SET LOCAL row_security = off;
WITH bounds AS (
  SELECT :'task'::text AS task, :'start'::timestamptz AS lo, :'stop'::timestamptz AS hi
), scope AS (
  SELECT t.id, t.org_id, t.owner_user_id, b.lo, b.hi
  FROM public.tasks t JOIN bounds b ON b.task=t.id
  WHERE current_user='ot190_audit' AND current_database()='ot190_2471_receipt' AND current_setting('is_superuser')='off' AND t.owner_user_id='wang' AND t.project_id='mall-core' AND t.title='mn01 G3 190-2471'
    AND t.id ~ '^[0-9a-f]{32}$' AND t.id<>'3b6fe38d4721446c9ca52461bca26929'
    AND b.lo>='2026-12-28T16:53:20+08:00' AND b.hi>b.lo
    AND b.hi<=now() AND b.hi-b.lo<=interval '7 days'
), samples AS (
  SELECT a.id FROM public.artifacts a JOIN scope s
    ON a.task_id=s.id AND a.org_id=s.org_id
  WHERE a.kind='TRACE' AND a.storage_bucket='evidence-quarantine'
    AND a.sanitization_status IN ('QUARANTINED','REPLACED')
), rows AS (
  SELECT c.action, c.record->>'artifact_id' AS artifact,
    c.actor_id<>s.owner_user_id AND EXISTS (
      SELECT 1 FROM public.project_roles r WHERE r.project_id='mall-core'
      AND r.user_id=c.actor_id AND r.role='INDEPENDENT_SECURITY'
    ) AND NOT EXISTS (
      SELECT 1 FROM public.project_roles r WHERE r.project_id='mall-core'
      AND r.user_id=c.actor_id AND r.role='DEVELOPER'
    ) AS independent,
    to_jsonb(c)::text ~* $pattern$OT190-SYNTH-[a-f0-9]{32}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(glpat-|gh[pousr]_|github_pat_|sk-)[a-z0-9_.-]{8,}|(bearer|basic)[[:space:]]+[a-z0-9+/_.=-]{6,}|(postgres(ql)?(\+psycopg)?|https?)://[^ /]+@|(authorization|cookie|password|passwd|api[_-]?key|secret|access[_-]?token)[" ]*[=:][ "]*[^ ",}]+$pattern$ AS hit
  FROM public.control_audit c JOIN scope s ON c.task_id=s.id AND c.org_id=s.org_id
  WHERE c.created_at>=s.lo AND c.created_at<s.hi
), counts AS (
  SELECT (SELECT count(*) FROM scope) AS tasks,
    (SELECT count(*) FROM samples) AS samples,
    count(*) AS audit_rows,
    count(*) FILTER (WHERE action='quarantine-read') AS reads,
    count(DISTINCT artifact) FILTER (WHERE action='quarantine-read'
       AND independent AND artifact IN (SELECT id FROM samples)) AS covered,
    count(*) FILTER (WHERE action='quarantine-read'
       AND (independent IS NOT TRUE OR NOT EXISTS (SELECT 1 FROM samples WHERE id=artifact))) AS unmatched,
    count(*) FILTER (WHERE hit) AS hits
  FROM rows
)
SELECT json_build_object('tasks',tasks,'samples',samples,'audit_rows',audit_rows,
  'review_events',reads,'reviewed_samples',covered,'unmatched',unmatched,
  'hit_rows',CASE WHEN audit_rows>0 AND samples>0 THEN hits END,
  'audit_coverage',CASE WHEN tasks<>1 OR samples=0 OR audit_rows=0 THEN 'UNVERIFIED'
  WHEN covered=samples AND unmatched=0 THEN 'COMPLETE' ELSE 'INCOMPLETE' END)
FROM counts;
ROLLBACK;
