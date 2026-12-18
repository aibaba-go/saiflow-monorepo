# SaiFlow Native Observability Implementation Plan

> **For agentic workers:** Use executing-plans; execute the approved native-component replacement without additional ordinary confirmation.

**Goal:** Deploy native Grafana, Prometheus and Collector monitoring to TEST, then enable the separately approved official automatic instrumentation on six backends and verify real HTTP/DB traces and the private access port.

**Architecture:** Retain central Prometheus/Loki/Tempo named volumes and Blackbox. Grafana uses native data sources, dashboards and managed alerts. Each host uses Collector; a standard HAProxy Docker GET-only proxy enables native container stats and source dynamic filelog, while central sqlquery reads bounded SECURITY DEFINER aggregates. No custom monitoring frontend/backend is deployed.

**Tech Stack:** Grafana, Prometheus, OpenTelemetry Collector Contrib 0.167.0, Loki, Tempo, Blackbox, HAProxy, Docker Compose, PostgreSQL aggregate SQL.

**Spec:** specs/observability-control/spec.md and specs/observability-signals/spec.md; confirmed native architecture and HTML prototype on 2026-12-18. Earlier custom implementation and migration evidence remains in verification.md, not proof of this replacement.

## Global Constraints
- TEST only; business source 172.16.1.151 and central 172.16.1.185. Grafana forwarding port 18080 binds private central IP.
- Tasks 1–3 were monitoring-only. Task 4 separately permits six TEST backend replacements; frontend, database and central Archery/MySQL/Redis/goInception remain protected. Compare IDs, StartedAt and RestartCount before/after.
- Preserve existing named storage volumes, SQLite and monitoring configuration backups. Reversibly stop old web/control/probes; never compose down -v or remove orphans.
- SQL text/parameters/body/credentials off. Native safe logs remain auxiliary; only Task 4 enables official startup instrumentation. Never fabricate traces, Worker business progress or journeys.
- Metrics freshness and no-data are explicit. Standard Docker proxy has no public port and only necessary GET paths; Collector has no socket mount.
- Keep unrelated dirty files unchanged. No Git commit/push, production or CI gate changes. Authorized direct SSH TEST deployment is not evidence of GitHub CI success.
- Temporary outputs only temp/. Verification evidence only verification.md. SSH secrets never printed and temporary credential file removed after completion.

## Review Focus
- Missing/expired signals must not become zero or healthy.
- Docker API cannot mutate containers; proxy access is limited to dedicated network.
- Raw logs or SQL must not leak signed URLs, parameters, credentials or document text.
- SQL backlog predicate and historical/recent OCR failure semantics must remain accurate.
- Grafana provisioning and login must work against real data, not only valid JSON.

### Task 1: Native configuration (FR-OBS-001..005,010..013)
**Files:** scripts/monitoring/{compose-central,compose-node,collector-central,collector-node,prometheus-central}.yaml, nodes.json, probes.sql; native Grafana provisioning/dashboard files and Docker proxy config.
**Interfaces:** Grafana3000 -> private18080; internal Prometheus9090/Loki3100/Tempo3200; authenticated private OTLP4318; source private8888/8889 pulled by central. Native sqlquery reads monitoring.snapshot() using existing restricted DSN, outputs named gauges with business host_ip.
- [x] Capture actual host resources and business identity baseline; read official receiver documentation.
- [x] Configure standard components with resource limits, distinct service/host labels, native filelog discovery and safe log whitelist.
- [x] Configure real Grafana data sources, Chinese dashboards and native managed rules; clearly label missing runtime/journey/notification coverage.
- [x] Validate Compose, Collector, Prometheus, HAProxy, SQL and dashboard/rule references; test no socket mutation and no sensitive forwarding.

### Task 2: Monitoring-only TEST replacement (FR-OBS-010,011)
**Files:** Deployment scratch scripts under temp/; retained remote backups under /opt/saiflow-monitor/.
**Interfaces:** Existing SSH helper restricts remote uploads to monitoring directory; credentials read from ignored file. Explicit monitor project/service selection; no business compose commands.
- [x] Back up configs/identity state and preserve named volumes; pull verified official images.
- [x] Apply minimal role/function updates transactionally; validate receiver configurations before switching collectors.
- [x] Deploy proxy/Collector and verify fresh metrics/logs, then deploy Grafana on temporary validation port before replacing old web listener.
- [x] Stop old custom services reversibly and switch verified Grafana to 172.16.1.185:18080; retain rollback instructions and original configs.

### Task 3: Real verification and delivery (FR-OBS-004,005,010..013)
**Files:** Existing verification.md and temp/ validation outputs/screenshots.
**Interfaces:** Real Grafana login/API/browser, Prometheus queries, Loki safe log searches, native managed alert states, before/after identities and private listeners.
- [x] Verify data source health, fresh host/container/DB/business metrics, real logs and genuine OCR failure evidence where present; no fabricated business errors.
- [x] Browser-test login, dashboards, filters, no-data and alerts; verify actual bind and unauthenticated rejection.
- [x] Compare every protected container identity/start/restart count; verify no public telemetry/database/proxy mappings and no unrelated firewall changes.
- [x] Review configuration separately from implementation; record verified and unverified coverage, rollback and port; remove temporary SSH password file. No commit or push.

### Task 4: Approved standard automatic instrumentation (FR-OBS-010,012)
**Authorization:** On 2026-12-18 the user changed the direction to automatic instrumentation + diagnostic logs + Prometheus metrics and explicitly permitted TEST business restarts. Tasks 1–3 describe the preceding no-restart phase; that historical constraint no longer prohibits this task's six backend replacements.
**Files:** scripts/monitoring/business-telemetry.yaml, Dockerfile.autoinstrument, requirements-autoinstrument.txt, collector-node.yaml, collector-central.yaml and native Grafana dashboards/data sources. No local business source is included in the derived TEST image.
**Interfaces:** Official opentelemetry-instrument wraps the original six backend commands; SDK -> local Collector4318 -> authenticated central Collector -> Tempo. Standard SDK HTTP histograms -> Collector Prometheus exporter -> Prometheus. Safe file logs remain complementary.
- [x] Write a failing configuration regression test for official scopes, privacy filtering, bounded export, six commands and disabled legacy MONITOR initialization; watch it fail before updating configuration.
- [x] Pin matching official SDK/instrumentation packages; derive the actual running TEST image without changing unrelated business dependencies. Use 10% parent-based sampling, W3C propagation, 256-entry span queue, 2-second batch export and 1-second exporter timeout; no SDK log exporter, SQL parameters or captured HTTP headers.
- [x] Permit only installed official instrumentation scopes; normalize span names/status, drop span events and retain only safe attributes. Filter metric attributes and recognize structured HTTP access logs; validate with the official Collector image and regression tests.
- [x] Save current six commands/image IDs and compose override; build and test the derived image before replacing services. Apply only the six named backends with no dependencies, no DB migrations, no frontend/infrastructure restarts and no production changes.
- [x] Verify real safe HTTP/DB spans in Tempo and through Grafana, standard HTTP metrics, safe complementary logs (automatic log trace-ID correlation remains unimplemented) and health with an unreachable collector using an isolated one-shot container. Verify untouched identities and final native UI. Record rollback and remaining coverage in verification.md; no commit/push.

### Task 5: Approved native service graph (FR-OBS-002,004,010,012)
**Authorization:** The user approved the proposed Tempo metrics-generator, internal Prometheus remote-write receiver and Grafana serviceMap configuration. Only central monitoring components may change; do not restart business services or relax privacy filtering.
**Files:** scripts/monitoring/tempo.yaml, compose-central.yaml, grafana-provisioning/datasources/saiflow.yaml, scripts/tests/test_monitoring_autoinstrument.py; this plan, observability-control delta and verification.md.
**Interfaces:** New safe spans -> Tempo service-graphs processor -> internal prometheus:9090/api/v1/write -> Grafana Tempo serviceMap referencing saiflow-prometheus. Existing named volumes and private listener remain unchanged.
- [x] Add tests for a valid Prometheus datasource link, enabled bounded graph generation with persistent WAL and safe database type recognition, and an internal-only remote-write receiver. Run the scripts Python suite and observe the three missing configurations fail before implementation.
- [x] Add serviceMap, service-graphs processing only, 2 workers/1000 pending edges/10000 active-series cap, safe database type attributes and WAL under /var/tempo; enable Prometheus remote-write reception without published ports. Run the whole scripts Python suite, OpenSpec strict and git diff --check.
- [x] Verify with the installed Tempo/Prometheus versions; back up the current central configuration and identity baseline. Recreate only central Tempo/Prometheus as required and reload Grafana datasource provisioning, preserving all volumes and protected containers.
- [x] Read back real traces_service_graph_request_total and use the actual Grafana Service Graph view to verify the missing-datasource notice is gone and observed edges are rendered. Record sampling/no-history/privacy limitations, rollback and SSH credential cleanup. If authentication is unavailable, leave deployment pending and record the blocker rather than claiming success.
