#!/usr/bin/env bash
# Static checks on the deploy configuration that the CI stack job then exercises for real.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/lib.sh
source "$here/lib.sh"
deploy="$here/../deploy"

# During first initialisation the postgres image runs a temporary server on the Unix
# socket only; probing over TCP (127.0.0.1) avoids reporting "ready" too early.
check "compose healthcheck probes over TCP" grep -q 'pg_isready -h 127.0.0.1' "$deploy/compose.yaml"
check "restore-check waits over TCP" grep -q 'pg_isready -h 127.0.0.1' "$deploy/restore-check.sh"
check "postgres publishes no ports" bash -c "! awk '/^  postgres:/{p=1;next} /^  [a-z]/{p=0} p' '$deploy/compose.yaml' | grep -v '^ *#' | grep -q 'ports:'"
# B-2a: LINE and SMTP settings reach the backend from /opt/saiflow/.env (empty = feature off).
backend="$(awk '/^  saiflow-be-api:/{p=1;next} /^  [a-z]/{p=0} p' "$deploy/compose.yaml")"
for var in LINE_CHANNEL_ID LINE_CHANNEL_SECRET LINE_LOGIN_REDIRECT_URIS LINE_WEB_CHANNEL_ID LINE_WEB_CHANNEL_SECRET SMTP_HOST SMTP_PORT SMTP_USERNAME SMTP_PASSWORD SMTP_FROM SMTP_SECURITY; do
  check "backend receives $var" grep -q "$var: \${$var:-" <<<"$backend"
  check "env.example lists $var" grep -q "^$var=" "$deploy/env.example"
done
# harden-identity: uvicorn must trust Caddy's X-Forwarded-For, or every guest shares one
# rate-limit bucket (AC-FR-SYS-010-07). Safe because the backend publishes no port.
check "backend trusts the proxy's forwarded address" grep -q "FORWARDED_ALLOW_IPS: \"\*\"" <<<"$backend"
check "backend publishes no ports" bash -c "! grep -v '^ *#' <<<\"\$1\" | grep -q 'ports:'" _ "$backend"
# harden-identity: a separate migration account (AC-FR-SYS-003-06)
migrate="$(awk '/^  saiflow-be-migrate:/{p=1;next} /^  [a-z]/{p=0} p' "$deploy/compose.yaml")"
check "migrate service runs as the migration account" grep -q 'DB_USER: saiflow_v3_migrator' <<<"$migrate"
check "migrate service reads DB_MIGRATE_PASSWORD" grep -qF "DB_PASSWORD: \${DB_MIGRATE_PASSWORD:-}" <<<"$migrate"
check "migrate service grants to the app role" grep -q 'DB_APP_USER: saiflow_v3_app' <<<"$migrate"
check "migrate service is a tool, not started by up" grep -qF 'profiles: ["tools"]' <<<"$migrate"
check "backend still runs as the app role" grep -q 'DB_USER: saiflow_v3_app' <<<"$backend"
check "env.example lists DB_MIGRATE_PASSWORD" grep -q '^DB_MIGRATE_PASSWORD=' "$deploy/env.example"
check "bootstrap generates DB_MIGRATE_PASSWORD" grep -qF "DB_MIGRATE_PASSWORD=\$(openssl rand" "$here/../vps-bootstrap.sh"
check "restore-check creates the migration role" grep -q 'CREATE ROLE saiflow_v3_migrator' "$deploy/restore-check.sh"
check "role SQL is outside postgres-init (initdb runs *.sql)" test -f "$deploy/db-roles.sql" -a ! -e "$deploy/postgres-init/db-roles.sql"
wf="$here/../../.github/workflows"
check "deploy copies the role setup files" bash -c "grep -q 'scripts/deploy/db-roles.sh' '$wf/deploy.yml' && grep -q 'scripts/deploy/db-roles.sql' '$wf/deploy.yml'"
check "CI stack uses the role setup and migrate service" bash -c "grep -q 'db-roles.sh' '$wf/ci.yml' && grep -q 'saiflow-be-migrate' '$wf/ci.yml' && grep -q DB_MIGRATE_PASSWORD '$wf/ci.yml'"
# M4: the app role never creates objects; the migration account does
check "01-app-user.sh grants no CREATE" bash -c "! grep -q 'CREATE ON DATABASE' '$deploy/postgres-init/01-app-user.sh'"
# rebuild-notifications: the reminder process (FR-SYS-037)
reminders="$(awk '/^  saiflow-be-reminders:/{p=1;next} /^  [a-z]/{p=0} p' "$deploy/compose.yaml")"
check "reminders service exists" test -n "$reminders"
check "reminders service runs the loop" grep -qF 'command: ["python", "-m", "app.cli", "reminders-loop"]' <<<"$reminders"
check "reminders service runs as the app role" grep -q 'DB_USER: saiflow_v3_app' <<<"$reminders"
check "reminders service publishes no ports" bash -c "! grep -v '^ *#' <<<\"\$1\" | grep -q 'ports:'" _ "$reminders"
for var in SMTP_HOST SMTP_PORT SMTP_USERNAME SMTP_PASSWORD SMTP_FROM SMTP_SECURITY; do
  check "reminders service receives $var" grep -q "$var: \${$var:-" <<<"$reminders"
done
check "reminders service receives REMINDERS_ENABLED" grep -qF "REMINDERS_ENABLED: \${REMINDERS_ENABLED:-true}" <<<"$reminders"
check "env.example lists REMINDERS_ENABLED" grep -q '^REMINDERS_ENABLED=' "$deploy/env.example"
# web-admin-console: OCR and LLM keys reach the backend from .env (FR-SYS-005; empty = not configured)
for var in TEXTIN_APP_ID TEXTIN_SECRET_CODE DOCAI_PROJECT_ID DOCAI_LOCATION DOCAI_PROCESSOR_ID DOCAI_PROCESSOR_VERSION LLM_API_KEY; do
  check "backend receives $var" grep -q "$var: \${$var:-" <<<"$backend"
  check "env.example lists $var" grep -q "^$var=" "$deploy/env.example"
done
# ocr-scan-flow: originals in a private GCS bucket for the backend and the OCR worker; the
# worker is its own service (ADR-009 class C) with the engine and LLM keys.
for var in GCS_BUCKET GCS_CREDENTIALS_FILE DOWNLOAD_TICKET_SECRET; do
  check "backend receives $var" grep -q "$var: \${$var:-" <<<"$backend"
  check "env.example lists $var" grep -q "^$var=" "$deploy/env.example"
done
ocr="$(awk '/^  saiflow-be-ocr:/{p=1;next} /^  [a-z]/{p=0} p' "$deploy/compose.yaml")"
check "ocr worker service exists" test -n "$ocr"
check "ocr worker runs the loop" grep -qF 'command: ["python", "-m", "app.cli", "ocr-worker-loop"]' <<<"$ocr"
check "ocr worker runs as the app role" grep -q 'DB_USER: saiflow_v3_app' <<<"$ocr"
check "ocr worker publishes no ports" bash -c "! grep -v '^ *#' <<<\"\$1\" | grep -q 'ports:'" _ "$ocr"
for var in GCS_BUCKET GCS_CREDENTIALS_FILE TEXTIN_APP_ID TEXTIN_SECRET_CODE DOCAI_PROJECT_ID DOCAI_LOCATION DOCAI_PROCESSOR_ID DOCAI_PROCESSOR_VERSION LLM_API_KEY; do
  check "ocr worker receives $var" grep -q "$var: \${$var:-" <<<"$ocr"
done
check "ocr worker receives OCR_WORKER_ENABLED" grep -qF "OCR_WORKER_ENABLED: \${OCR_WORKER_ENABLED:-true}" <<<"$ocr"
check "env.example lists OCR_WORKER_ENABLED" grep -q '^OCR_WORKER_ENABLED=' "$deploy/env.example"
check "the secrets folder (service-account key) is mounted read-only" bash -c "grep -qF './secrets:/run/secrets:ro' <<<\"\$1\" && grep -qF './secrets:/run/secrets:ro' <<<\"\$2\"" _ "$backend" "$ocr"
# admin-impersonate-user: the admin's one-time link points at web-pc's own host (FR-SYS-145)
check "backend receives WEB_PC_ORIGIN from APP_HOST" grep -qF "WEB_PC_ORIGIN: https://\${APP_HOST:?}" <<<"$backend"
# shellcheck disable=SC2016
check "database volume can be isolated for test" grep -qF 'name: ${POSTGRES_VOLUME:-saiflow_pgdata}' "$deploy/compose.yaml"
check "env.example documents the database volume" grep -q '^POSTGRES_VOLUME=' "$deploy/env.example"
check "backend receives REPORT_EMBED_ORIGINS with an empty default" grep -qF "REPORT_EMBED_ORIGINS: \${REPORT_EMBED_ORIGINS:-}" <<<"$backend"
check "env.example lists REPORT_EMBED_ORIGINS" grep -q '^REPORT_EMBED_ORIGINS=' "$deploy/env.example"
for var in DATA_SOURCE_KEY DATA_SOURCE_ALLOWED_HOSTS REPORT_DB_PASSWORD; do
  check "backend receives $var" grep -q "$var: \${$var:-" <<<"$backend"
  check "env.example lists $var" grep -q "^$var=" "$deploy/env.example"
done
check "backend pins the reporting account" grep -q 'REPORT_DB_USER: saiflow_v3_reporter' <<<"$backend"
# result-sync-db: the sync worker (FR-ENTRY-011); it decrypts the sync database passwords
# with DATA_SOURCE_KEY and never receives the default writer's password
sync="$(awk '/^  saiflow-be-sync:/{p=1;next} /^  [a-z]/{p=0} p' "$deploy/compose.yaml")"
check "sync worker service exists" test -n "$sync"
check "sync worker runs the loop" grep -qF 'command: ["python", "-m", "app.cli", "sync-worker-loop"]' <<<"$sync"
check "sync worker runs as the app role" grep -q 'DB_USER: saiflow_v3_app' <<<"$sync"
check "sync worker publishes no ports" bash -c "! grep -v '^ *#' <<<\"\$1\" | grep -q 'ports:'" _ "$sync"
for var in DATA_SOURCE_KEY DATA_SOURCE_ALLOWED_HOSTS; do
  check "sync worker receives $var" grep -q "$var: \${$var:-" <<<"$sync"
done
check "sync worker never receives SYNC_DB_PASSWORD" bash -c "! grep -q SYNC_DB_PASSWORD <<<\"\$1\"" _ "$sync"
check "no service receives SYNC_DB_PASSWORD as a separate variable" bash -c "! grep -qE '^ *SYNC_DB_PASSWORD:' '$deploy/compose.yaml'"
check "env.example lists SYNC_DB_PASSWORD" grep -q '^SYNC_DB_PASSWORD=' "$deploy/env.example"
# db-intranet-access: PostgreSQL is published only through the override, on DB_BIND_IP only
intranet="$deploy/compose.db-intranet.yaml"
check "intranet override publishes only DB_BIND_IP:5432" bash -c "[ \"\$(grep -v '^ *#' '$intranet' | grep -c ':5432')\" = 1 ] && grep -qF '\"\${DB_BIND_IP:?}:5432:5432\"' '$intranet'"
check "intranet override changes only postgres ports" bash -c "[ \"\$(grep -v '^ *#' '$intranet' | grep -cE '^ {2}[a-z]')\" = 1 ] && grep -q '^  postgres:' '$intranet'"
check "deploy copies the intranet override and compose-files.sh" bash -c "grep -q 'scripts/deploy/compose.db-intranet.yaml' '$wf/deploy.yml' && grep -q 'scripts/deploy/compose-files.sh' '$wf/deploy.yml'"
check "env.example lists DB_BIND_IP" grep -q '^DB_BIND_IP=' "$deploy/env.example"
# db-intranet-access: optional Archery site, mounted into Caddy only through its override
archery="$deploy/compose.archery.yaml"
check "Caddyfile imports optional sites" grep -qxF 'import /etc/caddy/sites-enabled/*.caddy' "$deploy/Caddyfile"
check "Archery site proxies to ARCHERY_UPSTREAM" bash -c "grep -qF '{\$ARCHERY_HOST}' '$deploy/caddy-sites/archery.caddy' && grep -qF 'reverse_proxy {\$ARCHERY_UPSTREAM}' '$deploy/caddy-sites/archery.caddy'"
check "Archery override mounts the site into Caddy" grep -qF './caddy-sites/archery.caddy:/etc/caddy/sites-enabled/archery.caddy:ro' "$archery"
check "Archery override passes both variables" bash -c "grep -qF 'ARCHERY_HOST: \${ARCHERY_HOST:?}' '$archery' && grep -qF 'ARCHERY_UPSTREAM: \${ARCHERY_UPSTREAM:?}' '$archery'"
check "Archery override publishes no ports" bash -c "! grep -v '^ *#' '$archery' | grep -q 'ports:'"
check "base compose mounts no optional site" bash -c "! grep -q 'sites-enabled' '$deploy/compose.yaml'"
check "deploy copies the Archery site and override" bash -c "grep -q 'scripts/deploy/compose.archery.yaml' '$wf/deploy.yml' && grep -q 'scripts/deploy/caddy-sites' '$wf/deploy.yml'"
check "CI validates the Caddyfile with the Archery site" grep -q 'ARCHERY_UPSTREAM' "$wf/ci.yml"
for var in ARCHERY_HOST ARCHERY_UPSTREAM; do
  check "env.example lists $var" grep -q "^$var=" "$deploy/env.example"
done
# monitor-entry: optional Monitor site, mounted into Caddy only through its override; HTTPS
# outside, the original Host and X-Forwarded-Proto: https passed to the upstream
monitor="$deploy/compose.monitor.yaml"
monitor_site="$deploy/caddy-sites/monitor.caddy"
# shellcheck disable=SC2016
check "Monitor site is named by MONITOR_HOST" grep -qxF '{$MONITOR_HOST} {' "$monitor_site"
# shellcheck disable=SC2016
check "Monitor site proxies to MONITOR_UPSTREAM" grep -qF 'reverse_proxy {$MONITOR_UPSTREAM} {' "$monitor_site"
check "Monitor site keeps the original Host" grep -qE '^\s*header_up Host \{host\}$' "$monitor_site"
check "Monitor site sends X-Forwarded-Proto https" grep -qE '^\s*header_up X-Forwarded-Proto https$' "$monitor_site"
check "Monitor override mounts the site into Caddy" grep -qF './caddy-sites/monitor.caddy:/etc/caddy/sites-enabled/monitor.caddy:ro' "$monitor"
check "Monitor override passes both variables" bash -c "grep -qF 'MONITOR_HOST: \${MONITOR_HOST:?}' '$monitor' && grep -qF 'MONITOR_UPSTREAM: \${MONITOR_UPSTREAM:?}' '$monitor'"
check "Monitor override publishes no ports" bash -c "! grep -v '^ *#' '$monitor' | grep -q 'ports:'"
check "deploy copies the Monitor override" grep -q 'scripts/deploy/compose.monitor.yaml' "$wf/deploy.yml"
check "CI validates the Caddyfile with the Monitor site" bash -c "grep -q 'MONITOR_UPSTREAM' '$wf/ci.yml' && grep -qF 'caddy-sites/monitor.caddy:/etc/caddy/sites-enabled/monitor.caddy:ro' '$wf/ci.yml'"
for var in MONITOR_HOST MONITOR_UPSTREAM; do
  check "env.example lists $var" grep -q "^$var=" "$deploy/env.example"
done
# mrp-entry: the optional sites of MRP, a separate product; same rules as Monitor
mrp="$deploy/compose.mrp.yaml"
mrp_site="$deploy/caddy-sites/mrp.caddy"
# shellcheck disable=SC2016
check "MRP site is named by MRP_HOST" grep -qxF '{$MRP_HOST} {' "$mrp_site"
# shellcheck disable=SC2016
check "MRP site proxies to MRP_UPSTREAM" grep -qF 'reverse_proxy {$MRP_UPSTREAM} {' "$mrp_site"
check "MRP site keeps the original Host" grep -qE '^\s*header_up Host \{host\}$' "$mrp_site"
check "MRP site sends X-Forwarded-Proto https" grep -qE '^\s*header_up X-Forwarded-Proto https$' "$mrp_site"
check "MRP override mounts the site into Caddy" grep -qF './caddy-sites/mrp.caddy:/etc/caddy/sites-enabled/mrp.caddy:ro' "$mrp"
check "MRP override passes both variables" bash -c "grep -qF 'MRP_HOST: \${MRP_HOST:?}' '$mrp' && grep -qF 'MRP_UPSTREAM: \${MRP_UPSTREAM:?}' '$mrp'"
check "MRP override publishes no ports" bash -c "! grep -v '^ *#' '$mrp' | grep -q 'ports:'"
check "deploy copies the MRP override" grep -q 'scripts/deploy/compose.mrp.yaml' "$wf/deploy.yml"
check "CI validates the Caddyfile with the MRP site" bash -c "grep -q 'MRP_UPSTREAM' '$wf/ci.yml' && grep -qF 'caddy-sites/mrp.caddy:/etc/caddy/sites-enabled/mrp.caddy:ro' '$wf/ci.yml'"
for var in MRP_HOST MRP_UPSTREAM; do
  check "env.example lists $var" grep -q "^$var=" "$deploy/env.example"
done
finish
