\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'saiflow_monitor_owner') THEN
    CREATE ROLE saiflow_monitor_owner NOLOGIN NOSUPERUSER NOINHERIT BYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'saiflow_monitor_probe') THEN
    CREATE ROLE saiflow_monitor_probe LOGIN NOSUPERUSER NOINHERIT NOBYPASSRLS CONNECTION LIMIT 2;
  END IF;
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO saiflow_monitor_probe, saiflow_monitor_owner', current_database());
END $$;
CREATE SCHEMA IF NOT EXISTS monitoring AUTHORIZATION saiflow_monitor_owner;
REVOKE ALL ON SCHEMA monitoring FROM PUBLIC;
GRANT USAGE ON SCHEMA saiflow_v3 TO saiflow_monitor_owner;
GRANT SELECT (status, created_at, updated_at) ON saiflow_v3.ocr_jobs TO saiflow_monitor_owner;
GRANT SELECT (status, next_attempt_at, rule_id, target_id, job_id, id, action)
  ON saiflow_v3.sync_events TO saiflow_monitor_owner;
GRANT SELECT (id, status) ON saiflow_v3.sync_rules, saiflow_v3.sync_targets TO saiflow_monitor_owner;
GRANT SELECT (key, value) ON saiflow_v3.system_settings TO saiflow_monitor_owner;
GRANT SELECT (status, paid_at, activated_at) ON saiflow_v3.payment_orders TO saiflow_monitor_owner;
GRANT SELECT (status) ON saiflow_v3.integration_consumptions TO saiflow_monitor_owner;
CREATE OR REPLACE FUNCTION monitoring.snapshot()
RETURNS TABLE(metric text, status text, value double precision)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
SET statement_timeout = '2s' SET lock_timeout = '200ms' AS $body$
  SELECT 'saiflow_ocr_jobs', s.status, count(j.status)::double precision
    FROM (VALUES ('QUEUED'), ('RUNNING'), ('SUCCEEDED'), ('FAILED')) AS s(status)
    LEFT JOIN saiflow_v3.ocr_jobs j ON j.status = s.status GROUP BY s.status
  UNION ALL
  SELECT 'saiflow_ocr_queue_oldest_age_seconds', '',
    COALESCE(EXTRACT(epoch FROM now()-min(created_at)), 0)::double precision
    FROM saiflow_v3.ocr_jobs WHERE status = 'QUEUED'
  UNION ALL
  SELECT 'saiflow_ocr_recent_failed_jobs', '', count(*)::double precision
    FROM saiflow_v3.ocr_jobs WHERE status='FAILED' AND updated_at >= now()-interval '15 minutes'
  UNION ALL
  SELECT 'saiflow_sync_runtime_enabled', '', CASE WHEN COALESCE(
    (SELECT (value->>'enabled')::boolean FROM saiflow_v3.system_settings WHERE key='sync.runtime'),
    true) THEN 1 ELSE 0 END::double precision
  UNION ALL
  SELECT 'saiflow_sync_due_events', '', count(*)::double precision
    FROM saiflow_v3.sync_events e JOIN saiflow_v3.sync_rules r ON r.id=e.rule_id
    JOIN saiflow_v3.sync_targets t ON t.id=e.target_id
    WHERE e.status IN ('PENDING', 'RETRYING') AND e.next_attempt_at <= now()
      AND (r.status = 'ACTIVE' OR e.action = 'PURGE') AND t.status='ENABLED'
      AND NOT EXISTS (SELECT FROM saiflow_v3.sync_events a
        WHERE a.job_id=e.job_id AND a.rule_id=e.rule_id AND a.id < e.id
        AND ((a.status IN ('PENDING','RETRYING') AND a.next_attempt_at > now())
          OR (a.action='PURGE' AND a.status='FAILED' AND e.action IS DISTINCT FROM 'PURGE')))
      AND COALESCE((SELECT (value->>'enabled')::boolean
        FROM saiflow_v3.system_settings WHERE key='sync.runtime'), true)
  UNION ALL
  SELECT 'saiflow_payment_unactivated_paid_orders', '', count(*)::double precision
    FROM saiflow_v3.payment_orders WHERE activated_at IS NULL
      AND paid_at < now()-interval '5 minutes' AND status IN ('pending', 'confirming')
  UNION ALL
  SELECT 'saiflow_consumption_records', s.status, count(c.status)::double precision
    FROM (VALUES ('PENDING'), ('RETRY_PENDING'), ('EXHAUSTED'), ('SUCCEEDED')) AS s(status)
    LEFT JOIN saiflow_v3.integration_consumptions c ON c.status=s.status GROUP BY s.status
  UNION ALL SELECT 'saiflow_monitor_snapshot_timestamp_seconds', '', EXTRACT(epoch FROM now())::double precision
  UNION ALL SELECT 'saiflow_db_connections', '', count(*)::double precision FROM pg_catalog.pg_stat_activity WHERE datname=current_database()
  UNION ALL SELECT 'saiflow_db_max_connections', '', current_setting('max_connections')::double precision
  UNION ALL SELECT 'saiflow_db_deadlocks', '', deadlocks::double precision FROM pg_catalog.pg_stat_database WHERE datname=current_database()
  UNION ALL SELECT 'saiflow_db_xact_commit', '', xact_commit::double precision FROM pg_catalog.pg_stat_database WHERE datname=current_database()
  UNION ALL SELECT 'saiflow_db_xact_rollback', '', xact_rollback::double precision FROM pg_catalog.pg_stat_database WHERE datname=current_database()
  UNION ALL SELECT 'saiflow_db_cache_hit_ratio', '', CASE WHEN blks_hit+blks_read>0 THEN blks_hit::double precision/(blks_hit+blks_read) ELSE 0 END FROM pg_catalog.pg_stat_database WHERE datname=current_database()
  UNION ALL SELECT 'saiflow_db_size_bytes', '', pg_database_size(current_database())::double precision;
$body$;
ALTER FUNCTION monitoring.snapshot() OWNER TO saiflow_monitor_owner;
REVOKE ALL ON FUNCTION monitoring.snapshot() FROM PUBLIC;
GRANT USAGE ON SCHEMA monitoring TO saiflow_monitor_probe;
GRANT EXECUTE ON FUNCTION monitoring.snapshot() TO saiflow_monitor_probe;
ALTER ROLE saiflow_monitor_probe SET default_transaction_read_only = on;
ALTER ROLE saiflow_monitor_probe SET statement_timeout = '2s';
ALTER ROLE saiflow_monitor_probe SET idle_in_transaction_session_timeout = '5s';
COMMIT;
