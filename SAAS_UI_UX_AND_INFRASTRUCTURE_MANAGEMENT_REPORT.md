# SaaS UI/UX Audit & Infrastructure Management Dashboard Design

**Module audited:** `msolutions_saas` 19.0.19.0.0 (control DB `msolutions`), repo `msolutions_custom` at `efddeea`
**Date:** 2026-12-12 · **Type:** audit + design only. No code, data or server was changed for this report.
**Companion:** `INFRASTRUCTURE_AUDIT_AND_SAAS_ARCHITECTURE_REPORT.md` (server facts referenced here come from it).

Legend: **[EXISTS]** verified in the source code · **[LIVE]** verified on the servers · **[PLANNED]** proposed, does not exist · **[FUTURE]** depends on infrastructure not yet deployed (K3s, Prometheus, replica…).

Screenshots: not captured in this pass (source-code audit). The two screens the owner shared (Active Customers list with `sidi`, `sameh`) match the code below.

---

## 1. Existing SaaS UI Inventory

### 1.1 Module building blocks [EXISTS]

| Layer | Content |
|---|---|
| Models | `saas.tenant` (1,903 lines), `saas.plan`, `saas.config` (singleton), `saas.backup`, `saas.backup.job`, `saas.backup.download`, `saas.audit.log`, `ir.module.module` (inherit) |
| Views | list/form for each model; 3 list variants of `saas.tenant` (records / active / demo) |
| OWL | one client action `msolutions_saas.simple_dashboard` (`SimpleDashboard`: JS 108, XML 95, SCSS 101 lines) |
| Controllers | `/saas/backup/download/<token>`, `/saas/backup/status/<token>`, `/saas/backup/stream/<token>` (auth public, token-gated, zip streaming) |
| Crons (10) | process pending tenants (1 min), stuck-tenant watchdog (5), enforce quotas (5), sync backup registry (30), sync reachability (5), expire trials (5), purge demos > 30 days (daily), process backup jobs (1), backup watchdog (5), prepare backup downloads (1) |
| Security | one gate group **SaaS Developer** (implied by Settings/Administrator); legacy **SaaS Manager** kept for compatibility; 3-layer defence: ACL CSV → record rules → `_check_developer_group()` in every RPC entry point |
| Host integration | reads files written by host scripts: `tenant_health.json` (reachability, orphan DBs), backup manifest; nginx maps rebuilt by `update_tenant_list.sh` every 2 s |
| Tests | `test_provisioning.py`, `test_security.py`, `test_trial.py` |

### 1.2 Backend methods with no UI [EXISTS, not reachable from menus]

| Method | What it does | Note |
|---|---|---|
| `dashboard_data()` | legacy card dashboard payload (disk usage, quota, password-once, backup state, health summary) | not called by any JS; CATALOG.md still documents the old card dashboard |
| `get_db_activity()` | per-tenant `pg_stat_activity`, `pg_stat_database`, blocking locks, `pg_stat_statements` (if installed) | useful for §5 — **reuse** |
| `shell_execute(query)` | runs arbitrary SQL on a tenant DB (30 s timeout, 500 rows, audit-logged as `shell_query`) | reachable by RPC for SaaS Developers; see §10 |
| `_health_summary()` | unreachable / stale / orphan DB counts | reuse |

---

## 2. Existing Navigation and Menu Structure [EXISTS]

```mermaid
flowchart TB
  R[SaaS - top menu, SaaS Developer only] --> D[Dashboard - OWL SimpleDashboard]
  R --> A[Active Customers - list, is_active_customer = True]
  R --> T[Demo Customers - list, trials]
  R --> C[Configuration]
  C --> C1[SaaS - settings form]
  C --> C2[Plans]
  C --> C3[Audit Log]
  C --> C4[Backups]
  C --> C5[Backup Jobs]
  C --> C6[Data Exports]
  X[Tenant Records action - no menu, opened from dashboard 'errors' link]
```

---

## 3. Existing Screens and Features Assessment

| Screen | Purpose / features [EXISTS] | Data source | Actions | Missing / UX problems | Suggested improvement |
|---|---|---|---|---|---|
| **Dashboard** (`SimpleDashboard`) | header "Customers"; 2 KPI buttons (Active / Demo) + proportional bar; attention chips (errors, trials ending ≤3 days, expired); "Demos by time left" (top 8); "Recently added" (6) | `simple_dashboard_data()` one RPC on load | New demo / New active customer, Make active, open lists/records | no refresh/auto-refresh; no infra, backup, reachability, storage KPIs (they exist in the model); no loading/error states; customer-only view | keep as **Customers** overview; add backup/reachability chips that already exist in the model; add an "Infrastructure" entry point |
| **Active Customers** list | name, company, URL, plan, created, quota, state badge, Active toggle | `saas.tenant` domain active | toggle moves tenant between `odoo_web` and `odoo_trial` | no backup/reachability/size columns (they exist on Tenant Records list); toggle is a routing change with no confirmation | add optional columns `backup_state`, `reachability_state`, size; confirm toggle |
| **Demo Customers** list | trial end, days left, expired, red/amber decorations | `saas.tenant` | Active toggle | same as above | same |
| **Tenant form** | Create / Retry / Open / Backup Now / Drop; status bar; plan, quota, active toggle, trial; admin login & once-shown password; tabs Settings (users count + Sync, Hide Apps), Backups (list with size, off-site flag, restic), Activity (audit log), Apps (modules before provisioning) | `saas.tenant` + relations | listed | **Drop confirmation says "There is no backup"** while code takes a pre-drop backup (`_backup_before_drop`) → misleading; no performance/DB tab although `get_db_activity()` exists; no storage gauge on the form (only in old dashboard) | fix wording; add **Performance** and **Database** tabs (§7) |
| **Tenant Records** (no menu) | all tenants incl. errors; Sync from Server; backup + reachability badges | `saas.tenant` | Sync | hidden: only reachable through dashboard error chip | put under Customers → All Tenants |
| **Configuration → SaaS** | default plan, quota, currency, price/GB, default apps | `saas.config` | save | — | add "Infrastructure endpoints" section (§9) |
| **Plans** | name, price, template DB, modules, template age / exists | `saas.plan` | edit | template rebuild is a host script, not a button | show last rebuild result |
| **Audit Log** | immutable list (write/unlink blocked) of 18 tenant actions | `saas.audit.log` | read | tenant-only actions; no infra/deploy events; no grouping/filters by type | extend into Change Log (§11) |
| **Backups** | registry synced from host manifest; Refresh server action | `saas.backup` | refresh | read-only, fine | add "last backup age" KPI |
| **Backup Jobs** | queued → dumping → uploading → done/failed, timings, message | `saas.backup.job` | read | — | surface failures as alerts |
| **Data Exports** | tokenized customer downloads, expiry, state machine, restore request helpers | `saas.backup.download` + controllers | read | restore has backend helpers (`_request_restore`) but no operator screen | design a guarded Restore flow later (§10) |
| **Public pages** (nginx) | 404 not found, 402 storage full, 403 trial ended, 503 maintenance, trial banner | static HTML | — | — | — |

**Style to follow:** the dashboard uses its own light SCSS (`o_ms_*`: big numbers, pills `active/demo`, panels, attention chips with tones) on top of Odoo 19 backend. New screens should reuse these classes and Odoo standard list/form/kanban/graph views — no new design system.

---

## 4. Missing UI Features

| Area | Status |
|---|---|
| Server health (web host, DB host CPU/RAM/disk) | missing |
| Containers / services (odoo_web, trial, gevent, worker, nginx, pgbouncer, postgres) | missing |
| PostgreSQL & PgBouncer metrics | missing (only per-tenant `get_db_activity()` with no UI) |
| Per-tenant performance (RPS, latency, errors, workers held) | missing — no data source yet ([FUTURE] Prometheus/Loki) |
| Scheduled actions monitoring per tenant | missing |
| Deployments / version tracking | missing (deploys run from GitHub Actions; no record in Odoo) |
| Infrastructure change history | missing (audit log is tenant-scoped) |
| Alerts & incidents | missing (only dashboard chips + MOTD/Telegram from backup scripts) |
| Kubernetes | does not exist on servers [LIVE] → [FUTURE] |
| Replica / HA status | does not exist [LIVE] → must be shown as "Not deployed" |

---

## 5. Proposed Infrastructure Dashboard

A new top-level section **SaaS → Infrastructure** inside `msolutions_saas`. Every widget carries a *provenance badge*: **Live**, **Planned**, **Not deployed**, **Data unavailable**, so nothing is shown as working when it is not.

### A. Infrastructure Overview
KPI cards: Web server (up/down, CPU %, RAM used/total, disk free), DB server (same), Containers running / expected, PostgreSQL connections used / max, PgBouncer client wait & pool use, Active tenants (with request in 30 min), App response p95, Backups (age of newest, failed count), Open alerts by severity. Kubernetes card shows **"Not deployed"** until K3s exists; then "single-node K3s on web host — no protection against web-server failure" as a permanent subtitle.

### B. Web Services
One row per service: **Odoo Interactive** (today `odoo_web`), **Odoo Heavy** [PLANNED], **Odoo Trial** (`odoo_trial`), **Odoo Gevent**, **Odoo Cron** (`odoo_worker`), **Edge**: Nginx today / **Envoy Gateway** [PLANNED with K3s]. Columns: replicas running/desired, health, CPU, RAM, restarts 24 h, image tag + git SHA, last scaling event, 5xx last hour.

### C. Database
PostgreSQL instances (1 today), clusters (1), customer DBs with size & connections, PgBouncer pools per DB (`cl_active`, `cl_waiting`, `sv_active`, `maxwait`), slow queries (requires `pg_stat_statements` — shows *"Extension not installed"* until Phase 2), health, backup status (existing models), Replication: **"Not deployed"** (no replica exists [LIVE]).

### D. Kubernetes [FUTURE]
Cluster (single node), node inventory/health (Ready, pressure flags), pods, deployments & replica counts, HPA (current/desired/metric), scaling history, restarts, events (Warning), failed rollouts, unhealthy services. Banner: *"Single-node K3s. A web-server outage stops every pod."*

### E. Deployment & Update Tracking (critical)
Timeline + table: version, previous version, image tag, git SHA, start/end, status, services updated, healthy replicas before/after, failed health checks, restarts during rollout, rollback link, DB migration status per tenant (`-u` result), logs link.

### F. Tenant Performance
Table: tenant, DB, status (Active / Idle / Heavy / Throttled / Unhealthy), active requests, p50/p95/p99, DB connections (PgBouncer per-DB), CPU-seconds where measurable, 4xx/5xx/429, last activity, workload limits (cap class). "Noisy" = above its cap or top share of workers **without touching its scheduled actions**.

### G. Background Jobs & Scheduled Actions
Per tenant: active crons, running now, due/pending (nextcall < now), failed (last run error from logs), last/next execution, duration, oldest pending (age), errors. Rule printed on the page: *"Monitoring only. Customer scheduled actions are never disabled by this system."*

### H. Alerts & Incidents
Alert types and fields as listed in §7.8; lifecycle: firing → acknowledged → resolved; links to logs and runbook; incident = group of alerts + timeline + related change.

---

## 6. Proposed Navigation and Menu Structure

```mermaid
flowchart TB
  R[SaaS] --> CU[Customers]
  CU --> CU1[Overview - existing dashboard]
  CU --> CU2[Active Customers]
  CU --> CU3[Demo Customers]
  CU --> CU4[All Tenants - existing Tenant Records]
  R --> IN[Infrastructure - PLANNED]
  IN --> IN1[Overview]
  IN --> IN2[Web Services]
  IN --> IN3[Database]
  IN --> IN4[Kubernetes - FUTURE]
  IN --> IN5[Tenant Performance]
  IN --> IN6[Scheduled Actions]
  R --> OP[Operations - PLANNED]
  OP --> OP1[Deployments]
  OP --> OP2[Change Log]
  OP --> OP3[Alerts and Incidents]
  OP --> OP4[Backups, Backup Jobs, Data Exports - moved from Configuration]
  R --> CF[Configuration]
  CF --> CF1[SaaS settings + Infrastructure endpoints]
  CF --> CF2[Plans]
  CF --> CF3[Audit Log]
```

Existing screens keep their actions and XML IDs; only menu parents move.

---

## 7. Detailed Page-by-Page Wireframes

Common states for every page: **Loading** — skeleton cards (grey blocks), no zeros; **Empty** — one sentence + next step; **Error / source down** — card turns grey with "Data unavailable — <source> not reachable since <time>", never a green status; **Stale** — data older than 3× its refresh interval shows an amber "stale" pill (same rule the module already uses for reachability). **Responsive:** KPI cards 4→2→1 per row; tables become stacked cards under 768 px; charts full width.

### 7.1 Infrastructure Overview
```
┌ Infrastructure ───────────────────────────────── [Last update 12:04:31 · auto 60s ⟳] ┐
│ [Web server ● Up ] [DB server ● Up ] [Containers 7/7] [Kubernetes ○ Not deployed]   │
│  CPU 6% RAM 3.3/24G  CPU 2% RAM 1.6/8G   restarts 24h: 0   single-node when deployed │
│ [PG conns 9/500] [PgBouncer wait 0 ms] [Active tenants 2/3] [p95 — Data unavailable] │
│ [Backups ● 21h ago] [Alerts: 0 crit · 1 warn]                                        │
├─ Capacity (24h chart: CPU / RAM / disk per host) ──────┬─ Open alerts ──────────────┤
│  ▁▂▂▃▂▁▁▂▅▃▂▁                                         │ ⚠ DB ports public (since…) │
├─ Recent changes (last 5 from Change Log) ──────────────┴────────────────────────────┤
│ 14:52 deploy ai_leadgen 19.0.1.3.2 ✓   09:10 backup nightly ✓   …                   │
└──────────────────────────────────────────────────────────────────────────────────────┘
```
Actions: none (read-only). Clicking a card opens its page.

### 7.2 Web Services
```
┌ Web Services ─────────────── filter: [All ▾] [Host ▾] search[____] ┐
│ Service        Repl  Health  CPU  RAM    Restarts  Version   5xx/h  │
│ Odoo Interactive 1/1  ●      3%  1.1G   0         19.0 @efddeea  0  │
│ Odoo Trial       1/1  ●      0%  0.7G   0         …               0  │
│ Odoo Gevent      1/1  ●      0%  0.2G   0                          │
│ Odoo Cron        1/1  ●      0%  0.2G   0  last cron loop 12:03     │
│ Odoo Heavy       — Planned                                         │
│ Edge: Nginx      1/1  ●  (Envoy Gateway — Planned with K3s)         │
└────────────────────────────────────────────────────────────────────┘
```
Record page: 24 h CPU/RAM chart, restarts list, errors (Loki excerpt), config fingerprint (workers, limits), version history.

### 7.3 Database
```
┌ Database ──────────────────────────────────────────────────────────┐
│ [PostgreSQL 16.14 ● primary] [Replica ○ Not deployed] [PITR ○ Off] │
│ [Conns 9/500] [Cache hit 99%] [Disk 11/72G] [Slow queries: ext. not installed] │
├ Databases ─────────────────────────────────────────────────────────┤
│ DB          Tenant   Size    Backends  Pool wait  Last backup  ●   │
│ sameh       sameh    82 MB   1         0 ms       21h           ●   │
│ sidi        sidi     106 MB  1         0 ms       21h           ●   │
│ msolutions  control  105 MB  3         —          21h           ●   │
│ tpl_*       template 72 MB   0         —          n/a               │
└────────────────────────────────────────────────────────────────────┘
```
Record page = existing `get_db_activity()` (sessions, locks, top queries) rendered as tabs.

### 7.4 Kubernetes [FUTURE]
Empty state today: *"Kubernetes is not deployed. Planned: single-node K3s on the web server (does not protect against a web-server outage)."* When deployed: Nodes table, Deployments table (desired/ready/updated/available), HPA table, Events stream (Warnings first), Pods with restart counts.

### 7.5 Deployments
```
┌ Deployments ─────────── [Status ▾] [Service ▾] [Date range] ┐
│ ● 2026-12-11 14:40  ai_leadgen 19.0.1.3.2  efddeea  ✓ 3m12s │
│   services: odoo_web, gevent, worker · healthy 1/1 → 1/1    │
│   migration: sameh ✓  sidi —  msolutions —                  │
│ ● 2026-12-10 …  ✗ failed health check → rolled back        │
└─────────────────────────────────────────────────────────────┘
```
Detail page: steps timeline (build → push → backup → migrate → rollout → verify), per-tenant migration rows, logs, "introduced alerts" list (alerts first fired within 60 min after this deploy).

### 7.6 Tenant Performance
```
┌ Tenant Performance ───── [Status ▾] [Plan ▾] [Window 1h ▾] search ┐
│ Tenant  Status  Req/min  p95    p99    DB conns  Errors  Cap  Last │
│ sameh   Active  14       420ms  1.3s   1/8       0       6    2m   │
│ sidi    Idle    0        —      —      0/8       0       6    3h   │
└────────────────────────────────────────────────────────────────────┘
```
Until Phase 2, columns from Prometheus/Loki show "Data unavailable"; DB conns comes from `pg_stat_activity` (available now).

### 7.7 Scheduled Actions
```
┌ Scheduled Actions ─ [Tenant ▾] [State: due/running/failed ▾] ┐
│ Monitoring only — customer automations are never disabled.   │
│ Tenant  Job                    Next run   Last   Dur   State  │
│ sameh   AI Lead Gen: cleanup   12:10      12:05  0.4s  ✓     │
│ sidi    Mail: fetch            overdue 7m 11:55  —     ⚠ due  │
│ KPIs: running 0 · due 1 · oldest pending 7 min · failed 24h 0 │
└──────────────────────────────────────────────────────────────┘
```

### 7.8 Alerts & Incidents
List: severity pill, title, service, tenant, first seen, last seen, state, related change. Detail: description, evidence (metric graph + log lines), suggested resolution (runbook text), history, linked incident. Actions: Acknowledge, Resolve (manual note), Link to change — all audit-logged.

---

## 8. Proposed Data Models and Relationships [PLANNED]

```mermaid
erDiagram
  SAAS_TENANT ||--o{ SAAS_TENANT_METRIC : has
  SAAS_TENANT ||--o{ SAAS_CRON_SNAPSHOT : has
  SAAS_TENANT ||--o{ SAAS_ALERT : affects
  SAAS_TENANT ||--o{ SAAS_DEPLOYMENT_TENANT : migrated_in
  SAAS_INFRA_SERVICE ||--o{ SAAS_SERVICE_SNAPSHOT : has
  SAAS_INFRA_SERVICE ||--o{ SAAS_ALERT : affects
  SAAS_INFRA_HOST ||--o{ SAAS_INFRA_SERVICE : runs
  SAAS_DEPLOYMENT ||--o{ SAAS_DEPLOYMENT_TENANT : includes
  SAAS_DEPLOYMENT ||--o{ SAAS_CHANGE : produces
  SAAS_CHANGE }o--o| SAAS_INCIDENT : related
  SAAS_INCIDENT ||--o{ SAAS_ALERT : groups
  SAAS_AUDIT_LOG }o--|| SAAS_TENANT : existing
```

| Model | Key fields | Retention |
|---|---|---|
| `saas.infra.host` | name, role (web/db), address, provenance, cpu/ram/disk last values, state, checked_at | permanent (few rows) |
| `saas.infra.service` | host_id, kind (interactive/heavy/trial/gevent/cron/edge/postgres/pgbouncer), runtime (docker/k3s), desired/ready replicas, image, git_sha, state, deployed (bool: Live vs Planned) | permanent |
| `saas.service.snapshot` | service_id, ts, cpu, ram, restarts, errors_5xx | 7 days raw, history lives in Prometheus |
| `saas.tenant.metric` | tenant_id, ts (5-min bucket), req, p95, p99, errors, db_conns, status | 30 days; long history in Prometheus |
| `saas.cron.snapshot` | tenant_id, cron_xmlid/name, nextcall, lastcall, active, running, last_error | latest per job + 7 days |
| `saas.deployment` | version, previous_id, image_tag, git_sha, started/finished, state, services, healthy_before/after, failed_checks, rollback_of_id, log_url, triggered_by | permanent |
| `saas.deployment.tenant` | deployment_id, tenant_id, modules, state, duration, error | permanent |
| `saas.change` | category (deploy/config/image/scaling/node/db/backup/restore/manual), actor (user or system), target, old_value, new_value, ts, result, incident_id, source_ref | permanent, write-once (same guard as `saas.audit.log`) |
| `saas.alert` | fingerprint, severity, service_id, tenant_id, title, description, first/last seen, state, log_url, runbook, incident_id | 180 days |
| `saas.incident` | name, severity, opened/closed, owner, summary, change_ids | permanent |

Existing `saas.audit.log` stays the tenant-action log; `saas.change` mirrors relevant audit rows via a `source_ref` (no duplication of logic).

---

## 9. API and Monitoring Integration Design

Principle: **Odoo stores summaries and events, Prometheus/Loki store time series.** The UI reads Odoo records; heavy charts are Grafana panels embedded by URL (or fetched server-side and cached). No browser → infrastructure calls.

```mermaid
flowchart LR
  subgraph HOST[Hosts]
    NE[node_exporter] --> PR[(Prometheus)]
    CA[cAdvisor / K3s metrics] --> PR
    PE[postgres_exporter] --> PR
    BE[pgbouncer_exporter] --> PR
    LG[Nginx + Odoo logs] --> LK[(Loki)]
    K8[K3s API - FUTURE]
    GA[GitHub Actions deploy]
    SH[host scripts: tenant_health.json, backup manifest - EXISTING]
  end
  AM[Alertmanager] -->|webhook /saas/infra/alert, HMAC| OD
  PR --> AM
  GA -->|webhook /saas/infra/deploy, HMAC| OD
  SY[Odoo cron: infra sync every 60 s] -->|PromQL instant queries| PR
  SY -->|LogQL count queries| LK
  SY -->|read-only list/watch, token| K8
  SH --> OD
  SY --> OD[(msolutions DB: saas.* models)]
  OD --> UI[OWL Infrastructure pages]
  GF[Grafana] -->|embedded panels| UI
```

| Source | How | Frequency | Cost control |
|---|---|---|---|
| Prometheus | Odoo cron runs ~15 PromQL instant queries (aggregated by service / by tenant) | 60 s | one batch, results upserted; no per-tenant query loops |
| Loki | LogQL `count_over_time` by `host` (tenant) for errors/latency buckets | 5 min | aggregated server side |
| Alertmanager | push webhook → `saas.alert` upsert by fingerprint | on event | no polling |
| GitHub Actions | push webhook at each step → `saas.deployment` | on event | no polling |
| K3s API [FUTURE] | read-only ServiceAccount (get/list/watch pods, deployments, hpa, events, nodes) | 60 s list, or watch | namespace-scoped RBAC |
| Docker (today) | small host agent script writes `services.json` (like `tenant_health.json`) | 60 s | file read, no Docker socket in Odoo |
| PostgreSQL | existing raw psycopg to `postgres` DB (`get_db_activity` pattern), `pg_stat_database` summary | 60 s | one query for all DBs |
| PgBouncer | via pgbouncer_exporter in Prometheus (stats user) | 60 s | — |
| Tenant crons | per tenant one SQL on `ir_cron` (nextcall, lastcall, active) via raw psycopg, read-only | 5 min | N tenants × 1 cheap query; batch, skip on timeout |
| Existing models | backups, jobs, reachability, audit log | already synced | reuse |

Endpoints (Odoo): `POST /saas/infra/alert`, `POST /saas/infra/deploy` — `auth="none"`, HMAC signature header, IP allow-list, idempotent by fingerprint/run id. Settings in `saas.config`: Prometheus URL, Loki URL, Grafana base URL, K3s API URL + token, webhook secret (stored in `ir.config_parameter`, group-restricted).

---

## 10. Permission and Security Design

| Group | Can |
|---|---|
| **SaaS Viewer** [PLANNED] | read Infrastructure, Performance, Deployments, Alerts (no tenant credentials, no SQL) |
| **SaaS Developer** [EXISTS] | everything today + acknowledge alerts |
| **SaaS Operator** [PLANNED] | run guarded operations (below) |
| **Administrator** | implies all |

Guarded operations [FUTURE] — restart service, scale service, rollback deployment, trigger backup (exists as *Backup Now*), maintenance mode (nginx map exists):
1. Button opens a **confirmation wizard**: target, impact text ("All tenants on odoo_web will see errors for ~20 s"), typed confirmation of the service/tenant name, reason (required).
2. Writes `saas.change` (state *requested*) + audit log **before** acting.
3. Action is queued to an operator agent on the host (pull model, like backup jobs today) — Odoo never holds Docker socket / cluster-admin rights.
4. UI shows **Pending → Running → Succeeded / Failed** only from the agent's confirmation and a post-check (e.g. readiness green); no optimistic "success" toast.
5. Rate limits: one operation per target at a time; rollback/scale require Operator + second confirmation.

Existing items to review:
- `shell_execute()` (arbitrary SQL on any tenant DB) is RPC-reachable by every SaaS Developer even without a UI. Keep audit logging, but restrict to a separate **SaaS SQL** group or remove; it bypasses every tenant's own access rules.
- The Drop confirmation text contradicts the pre-drop backup behaviour — fix wording so operators trust the screen.
- Webhook secrets and K3s token: `ir.config_parameter` readable only by Developer group; never sent to the browser.

---

## 11. Infrastructure Update Timeline Design

```mermaid
timeline
  title Change timeline (illustrative rendering, mixed real and sample events)
  2026-12-11 14h17 : Alert - nginx websocket upstream refused (real, error.log)
  2026-12-11 14h52 : Lead 87 reply posted by engine (real)
  2026-12-12 00h11 : Manual - dropped DBs minicash and noveen__old after backup (real)
  2026-12-12 03h30 : Nightly backup (sample)
```

- One chronological stream from `saas.change` with filters (category, service, tenant, actor, result) and a **"what changed before this alert?"** button on every alert: lists changes in the previous 2 h on the same service/tenant.
- Each change row: who (user / GitHub actor / system), what, old → new, when, result, related incident.
- Sources: deploy webhook, config-file hash watcher (nginx/odoo/pgbouncer conf fingerprints from the host agent), image tag changes, K3s scaling events [FUTURE], backup/restore jobs (existing models), tenant actions (existing audit log), manual actions from §10.
- The manual DB drop done on 2026-12-12 is an example of a change that today leaves **no trace in the control plane** — exactly the gap this timeline closes.

---

## 12. Implementation Roadmap

| Step | Scope | Depends on | Output |
|---|---|---|---|
| UI-0 (1–2 days) | menu re-grouping, Tenant Records menu, extra columns, Drop wording, refresh button + loading/error states on dashboard | nothing | better existing UI |
| UI-1 (1 week) | `saas.infra.host/service` + host agent `services.json`; Overview, Web Services, Database (with `get_db_activity()` tabs); provenance badges | nothing new on servers (read-only agent) | Live server/container/DB view |
| UI-2 (1 week) | `saas.change` + deploy webhook from GitHub Actions + `saas.deployment(.tenant)`; Deployments page; timeline | small edit to `deploy.yml` | update tracking |
| UI-3 (1 week) | Scheduled Actions page (read-only `ir_cron` snapshots) | nothing | cron visibility |
| UI-4 (1–2 weeks) | Prometheus/Loki/Alertmanager integration: Tenant Performance, Alerts & Incidents | infra Phase 2 (monitoring stack) | tenant metrics + alerts |
| UI-5 | Kubernetes page | K3s deployed (single node) | cluster view, clearly labeled single-node |
| UI-6 | Guarded operations + Operator group + host operator agent | UI-2 change log | safe actions with confirmed results |

Each step ships with tests in `msolutions_saas/tests` (access rights for new groups, webhook HMAC rejection, provenance shows "Not deployed" when a source is missing, no success state without confirmation).

**Do not rebuild:** tenant provisioning, quotas, backups, data exports, reachability, audit log — they exist and work; the new section links to them.
