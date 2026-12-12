# Infrastructure Audit & Multi-Tenant SaaS Architecture Report

**Platform:** M Solutions Odoo 19 SaaS (`*.msolutions-eg.com`)
**Audit date:** 2026-12-11 (server time, UTC 22:30–23:45)
**Companion report:** [`SAAS_UI_UX_AND_INFRASTRUCTURE_MANAGEMENT_REPORT.md`](SAAS_UI_UX_AND_INFRASTRUCTURE_MANAGEMENT_REPORT.md) — audit of the existing `msolutions_saas` UI and the design of the Infrastructure Management section.
**Method:** read-only SSH inspection of both servers (configs, `docker ps/stats/inspect`, logs, `pg_settings`, `pg_stat_*`), plus the repo `msolutions_custom`. Nothing was changed, restarted, installed or migrated. All secrets are redacted.

Legend used throughout: **[V]** = verified on the servers during this audit, **[L]** = taken from an existing log/report on the server (e.g. the September load test), **[A]** = assumption or estimate, stated as such.

---

## 1. Executive Summary

**What you have.** Two VPS hosts, Docker Compose, no Kubernetes **[V]**.
- *Web host* (8 vCPU, 24 GB RAM, 387 GB disk): Nginx → one shared Odoo tier (`odoo_web`, 4 prefork workers) for all paying tenants, a resource-capped `odoo_trial` (2 workers, 1 CPU / 2 GB) for trial tenants, `odoo_gevent` for websockets, `odoo_worker` for cron (1 cron thread), Redis (unused), and the lead-gen engine.
- *DB host* (4 vCPU, 8 GB RAM, 72 GB disk): PostgreSQL 16 (single instance, no replica, no WAL archiving), PgBouncer (transaction mode), MinIO.
- One database per tenant, chosen by subdomain (`dbfilter = ^%d$`). 11 databases, 705 MB total; 2 active customers (`sameh`, `sidi`), 1 expired trial (`minicash`), 1 archived (`noveen__old_*`), 3 templates and the control DB `msolutions` **[V]**.

**The good news.** The core design is already the right one for your goal: a *shared pool* of Odoo workers serves every database, PgBouncer releases idle tenants' backends after 60 s (`server_idle_timeout`) and caps every database at 10 backends (`max_db_connections`), so idle tenants hold nothing and no tenant can take all DB connections. Idle customers never need "waking": their DB is always online and any worker can serve them.

**What is wrong (top 8, by impact).**
1. **Web concurrency is tiny:** 4 HTTP workers on an 8-core / 24 GB box (only 3.3 GB RAM used). Four slow requests (a big report, an export) from **one** tenant block **every** tenant. This is today's real noisy-neighbor problem.
2. **No per-tenant fairness anywhere in the web tier:** no `limit_conn` / `limit_req` in Nginx, no request-class isolation (reports/exports share the same 4 workers as clicks), `limit_time_real = 1200 s`.
3. **SSH accepts passwords** on both hosts (57k / 38k failed attempts in auth.log). *Correction 2026-12-12:* the DB ports 5432/6432 are published on `0.0.0.0` with ufw inactive, but a `DOCKER-USER` iptables rule (`/usr/local/sbin/docker-user-fw.sh`, systemd `docker-user-fw.service`) already drops every source except the web host — verified closed from outside. Two superuser login roles exist.
4. **No HA and no point-in-time recovery:** single Postgres, `archive_mode = off`, no replica. Daily dumps only → RPO up to 24 h, RTO = manual restore.
5. **DB host disk is the first scale wall:** the September load test grew PG data ~0.42 GB per provisioned tenant and aborted at 100 tenants on a 40 GB guard **[L]**. With 62 GB free, the DB host fills at roughly 130–150 tenants **[A]**.
6. **One cron thread for all tenants:** `odoo_worker` has `max_cron_threads = 1`; at 100–500 tenants scheduled jobs will queue behind each other.
7. **Zero query observability:** no `pg_stat_statements`, `log_min_duration_statement = -1`, `track_io_timing = off`, no metrics stack. You cannot currently say *which tenant* causes load.
8. **Operational hygiene:** Nginx access log is 321 MB and Odoo `worker.log` 228 MB with no logrotate entry; 78 % of Nginx requests are 404 bot scans (`/.env`, `/wp-config.php`…); upstreams are resolved once at Nginx start (the documented "restart = 502 for all tenants" trap).

**Recommendation in one line.** Do **not** jump to Kubernetes now. With 2 active tenants and a 100–500 target, the fastest path to *fair, elastic, shared* performance is: (1) close the DB ports, (2) raise and split the Odoo worker pool with per-tenant concurrency limits in Nginx, (3) add tenant-level metrics, (4) add WAL archiving + a streaming replica, (5) grow the DB host. Kubernetes (k3s) becomes worth it when you need a second web node — roughly beyond 150–250 active tenants **[A]** — and the design below is ready for it.

---

## 2. Existing Infrastructure Inventory

### 2.1 Hosts [V]

| | Web host | DB host |
|---|---|---|
| Address | 95.111.249.129 (`vmi3120405`) | 185.205.244.134 (`vmi3403232`) |
| OS | Ubuntu 24.04.4, kernel 6.8 | Ubuntu (same family) |
| CPU / RAM / swap | 8 vCPU / 24 GB / none | 4 vCPU / 8 GB / none |
| Disk | 387 GB, 5 % used | 72 GB, 15 % used |
| Load (at audit) | 0.24–0.45, 3.3 GB RAM used | 0.03–0.09, 1.6 GB RAM used, iowait 0 % |
| Docker | 29.1.3, Compose, one bridge network `odoo_default` | Compose, network `backend` |
| Orchestrator | none (no kubectl/k3s/kubeadm) | none |
| Firewall | — | **ufw inactive** |

### 2.2 Containers [V]

| Host | Container | Image | Role | Limits | RAM now |
|---|---|---|---|---|---|
| Web | `odoo_nginx` | nginx:alpine | TLS, tenant routing, 80/443 public | none | 12 MB |
| Web | `odoo_web` | odoo:19 | HTTP for active tenants, `workers=4`, via PgBouncer | none | 1.08 GB |
| Web | `odoo_trial` | odoo:19 | HTTP for trial tenants, `workers=2`, via PgBouncer | 1 CPU, 2 GB | 659 MB |
| Web | `odoo_gevent` | odoo:19 | `/websocket` + longpolling on 8072, direct Postgres | none | 245 MB |
| Web | `odoo_worker` | odoo:19 | `--no-http`, cron only, `max_cron_threads=1`, direct Postgres as `odoo_provision` | none | 189 MB |
| Web | `odoo_redis` | redis:7-alpine | **unused** (empty keyspace, no code references it) | 2 GB maxmemory | 9 MB |
| Web | `leadgen_engine` | local | AI lead-gen engine | 1.5 GB, 1 CPU | 290 MB |
| DB | `odoo_db` | postgres:16.14 | all tenant DBs, `0.0.0.0:5432` | none | 960 MB |
| DB | `pgbouncer` | edoburu/pgbouncer | transaction pooling, `0.0.0.0:6432` | none | 9 MB |
| DB | `minio_storage` | minio/minio | object storage, localhost only; no Odoo config points to it **[A: purpose unclear]** | none | 190 MB |

### 2.3 Databases [V]

| DB | Size | Kind |
|---|---|---|
| sidi | 106 MB | customer |
| msolutions | 105 MB | control DB (`saas_control_db`, `msolutions_saas` app) + main site |
| noveen__old_20260917_132226 | 90 MB | archived tenant, still routed in Nginx |
| minicash | 84 MB | trial expired |
| sameh | 82 MB | owner tenant (CRM / lead gen) |

> Update 2026-12-12: on the owner's request `minicash` and `noveen__old_20260917_132226` were dropped after a backup (`/opt/backups/predrop_20261212/` on both hosts). Remaining: `sameh`, `sidi`, `msolutions`, `tpl_*`.
| tpl_basic / tpl_agriculture / tpl_furniture | 72 MB each | provisioning templates |

Total 705 MB. Roles: `odoo` (superuser), `odoo_admin` (superuser), `odoo_provision` (createdb, owns tenant DBs), `odoo_web` (no owner rights → cannot drop DBs; good), `pgbouncer_auth`.

### 2.4 Automation already in place [V]

- Web host systemd timers: `odoo-tenant-sync` (regenerates Nginx tenant maps), `odoo-tenant-health`, `odoo-cron-watchdog` (restarts `odoo_worker` if its cron thread dies), `odoo-backup` (03:30 daily), `odoo-backup-now`, `odoo-backup-restore`, `odoo-backup-manifest`, `sysstat`. Backups via restic to Backblaze B2 with an Object-Lock repo; last OK `2026-12-11T02:31Z`.
- DB host cron: `backup_all.sh` 02:00 daily, local retention 7 days.
- GitHub Actions in `msolutions_custom`: `deploy.yml` (pull + safe restart), `install-tenant-module.yml`, `deploy-leadgen-engine.yml`, `engine-command.yml`.
- `msolutions_saas` module: tenant registry (`saas.tenant`), plans, backups, audit log — already the seed of the "Tenant Registry" in §9.
- A load-test harness exists (`/opt/backups/loadtest_*`), last run 2026-09-15 up to 100 tenants.

---

## 3. Current Infrastructure Architecture Diagram

```mermaid
flowchart LR
  U[Users / browsers<br/>tenant.msolutions-eg.com] -->|443 TLS| N[odoo_nginx<br/>maps: tenants / trial / suspended / expired]
  subgraph WEB[Web host 95.111.249.129 - 8 vCPU / 24 GB]
    N -->|active tenants| W[odoo_web<br/>4 prefork workers]
    N -->|trial tenants| T[odoo_trial<br/>2 workers, 1 CPU / 2 GB]
    N -->|/websocket, /longpolling| G[odoo_gevent :8072]
    C[odoo_worker<br/>cron, 1 thread]
    R[(Redis - unused)]
    E[leadgen_engine]
    FS[(./filestore<br/>local disk, 299 MB)]
    W --- FS
    T --- FS
    G --- FS
    C --- FS
  end
  subgraph DB[DB host 185.205.244.134 - 4 vCPU / 8 GB]
    B[PgBouncer :6432<br/>transaction mode]
    P[(PostgreSQL 16<br/>11 DBs, no replica)]
    M[(MinIO)]
    B --> P
  end
  W -->|TLS 6432| B
  T -->|TLS 6432| B
  G -->|TLS 5432 direct| P
  C -->|TLS 5432 direct| P
  X[Internet] -.->|5432 and 6432 OPEN| DB
```

*Reading it:* every paying tenant shares the same 4 `odoo_web` workers; the database is picked per request from the Host header. Websocket and cron bypass PgBouncer and connect straight to Postgres (correct, because they need session features — see §6). The dotted arrow is the exposure to fix first.

---

## 4. Odoo Web Service Analysis

| # | Question | Finding |
|---|---|---|
| 1 | Instances | 4 Odoo containers: `odoo_web`, `odoo_trial`, `odoo_gevent`, `odoo_worker` **[V]** |
| 2 | Workers | web 4, trial 2, gevent 1 (+gevent loop), worker 0 HTTP + 1 cron thread **[V]** |
| 3 | Shared across DBs? | **Yes.** Prefork workers are DB-agnostic; any worker serves any tenant **[V: config]** |
| 4 | DB selection | `dbfilter = ^%d$` → the first label of the Host header is the DB name; `saas_dbfilter` (server-wide) lists DBs by CONNECT privilege because `odoo_web` doesn't own them **[V]** |
| 5 | dbfilter set? | Yes, `list_db = False`, DB-manager URLs blocked in Nginx **[V]** |
| 6 | Routing | Nginx `map $host` from generated files; unknown host → 404 page; trial → `odoo_trial`; maintenance 503; storage over quota 402; trial expired 403 **[V]** |
| 7 | Websocket / longpolling | Yes, `odoo_gevent:8072`, 24 h timeouts, buffering off **[V]** |
| 8 | Cron | Only `odoo_worker` (web/trial/gevent have `max_cron_threads = 0`). One thread loops over all DBs **[V]** |
| 9 | Cron isolation | Shared thread, no per-tenant isolation; a slow job in tenant A delays tenant B's jobs. Watchdog restarts the container if the thread dies **[V]** |
| 10 | Expensive background ops | Backup jobs (`SaaS: process backup jobs`), lead-gen, provisioning (DB copy from template ≈ 3.5–5.7 s each **[L]**) |
| 11 | CPU / RAM | `odoo_web` 1.08 GB for 4 workers (~280–330 MB/worker RSS); whole web host uses 3.3 / 24 GB **[V]**. 2026-12-11: ~6,500 HTTP requests logged by `odoo_web`, ~84 over 2 s **[V: log, approximate]** |
| 12 | Heavy tenant behaviour | A request holds a worker until done (up to `limit_time_real` 1200 s). 4 such requests = whole active tier blocked; Nginx then queues/timeouts other tenants (600 s proxy timeouts) |
| 13 | Limits of sharing | see below |

**Limits of a shared Odoo worker pool (verified by Odoo's design, not measured here):**
- *No fairness inside Odoo.* A prefork worker takes whatever request the socket gives it; there is no per-DB queue or weight.
- *Registry cache per worker per DB.* Each worker keeps an LRU of loaded registries (sized from `limit_memory_soft` ÷ ~15 MB ≈ 200 entries). A tenant whose registry is not loaded in the worker that receives its request pays a **registry load (≈1–5 s, [A])** — this is the only real "cold start" in your setup, and it happens after worker recycling (memory soft limit / `limit_request = 8192`) or on the first hit after a deploy. More tenants → more memory per worker → more frequent recycling. Mitigation: enough RAM per worker, `limit_memory_soft` sized to keep ~N hot registries, and pre-warming.
- *Same code for all.* Every tenant runs the same addons path; a module upgrade is per DB (`-u` per tenant) and must be orchestrated.
- *Isolation is logical, not physical.* Data isolation relies on dbfilter + Host header (secure enough with `list_db=False` and blocked DB manager), but CPU/RAM isolation does not exist inside one container.

**Horizontal scaling consequences.**

| Topic | Today | With several Odoo replicas |
|---|---|---|
| Sessions | files in `data_dir/sessions` on the shared `./filestore` volume | must stay on a shared volume (same host: free; multi-host: NFS/CephFS) or move to a DB/Redis session store (custom module) |
| Filestore / attachments | local `./filestore` (299 MB), all containers share it | needs shared storage or S3-compatible attachment storage (MinIO is already deployed); NFS is simplest, S3 needs a module and migration |
| Scheduled jobs | one cron container | keep cron in a *separate* deployment (1–N replicas); Odoo crons use row locks so several cron runners are safe |
| DB connections | web 4×8 + trial 2×4 (+ gevent/cron direct) | every replica × workers × `db_maxconn`; PgBouncer absorbs this, Postgres backend count stays capped by `max_db_connections` |
| Long requests | same pool | route reports/exports to a dedicated "heavy" pool |
| Websocket | single gevent | gevent replicas need sticky routing per connection only (bus uses Postgres NOTIFY, so any replica works) |

---

## 5. PostgreSQL Architecture Analysis

**Topology [V]:** one PostgreSQL 16.14 container, all tenant DBs, data on host disk `/opt/docker/postgres`, no replica (`pg_stat_replication` empty), no Kubernetes.

| Setting | Value | Assessment for 8 GB / 4 vCPU |
|---|---|---|
| shared_buffers | 1 GB | OK now; 2 GB recommended at scale |
| effective_cache_size | 3 GB | low; ~5–6 GB |
| work_mem | 16 MB | OK; watch with many parallel sorts |
| maintenance_work_mem | 256 MB | OK |
| max_connections | 500 | **too high** for 8 GB; with PgBouncer 150–200 is enough and safer |
| max_wal_size / min | 4 GB / 1 GB | OK; checkpoints 99.6 % timed (15,583 timed vs 58 requested) |
| wal_level | replica | ready for a standby |
| archive_mode | **off** | no PITR |
| statement_timeout / idle_in_transaction_session_timeout | 0 / 0 | no protection against stuck transactions |
| log_min_duration_statement | -1 | slow queries invisible |
| shared_preload_libraries | empty | no `pg_stat_statements` |
| track_io_timing | off | no IO latency attribution |
| jit | on | usually off for OLTP like Odoo |
| autovacuum | on, 3 workers, naptime 60 s | default; fine at this size |
| ssl / password_encryption | on / scram-sha-256 | good |

**Live state [V]:** 9 client backends (mostly idle), 0 waiting locks, no transaction older than 1 min, 0 deadlocks, buffer cache hit 99–100 % on every DB, 0 temp files, disk iowait 0 %. **There is no DB performance problem today.** IOPS/latency per query cannot be measured without `track_io_timing` / `pg_stat_statements` (not available).

**Backups [V]:** daily dumps on the DB host (02:00, 7 days local) and per-tenant restic backups from the web host to Backblaze B2 with Object Lock (daily 03:30). No WAL archive → restore point = last dump.

**Sharing PostgreSQL between tenants — recommendations:**
- *One instance for all tenants* is right until roughly 150–300 active tenants on a 16–32 GB host **[A]**. Fair sharing at DB level is enforced by PgBouncer's per-DB cap (§6) plus `statement_timeout` per role.
- *Add a second cluster* when: disk or RAM of one host is exhausted, a tenant needs a different PG major/maintenance window, or one tenant's IO repeatedly hurts others. Distribute by size/activity class (shard "big" tenants together, never by alphabet).
- *Moving a high-load tenant safely:* (1) put tenant in maintenance (existing 503 map), (2) `pg_dump -Fc` / `pg_restore` (or logical replication for zero-downtime on big DBs), (3) change that tenant's PgBouncer `[databases]` entry to the new host, (4) reload PgBouncer, (5) remove maintenance, (6) keep the old DB read-only 7 days. The `[databases] * = host=db` wildcard makes per-tenant re-pointing a one-line change.
- *Preventing a tenant from hurting others:* per-DB backend cap (exists), `statement_timeout` on `odoo_web` (e.g. 120 s, raised for the heavy pool), `idle_in_transaction_session_timeout` 60 s, `pg_stat_statements` to find the culprit. Separate instances are only needed for hard IO isolation or contractual isolation.

---

## 6. PgBouncer Configuration and Analysis

**Config [V]:**

| Parameter | Value | Meaning |
|---|---|---|
| pool_mode | transaction | backend returned after each transaction |
| `[databases]` | `* = host=db port=5432 auth_user=pgbouncer_auth` | one wildcard: every DB gets its own pool on demand |
| default_pool_size | 5 | 5 backends per (db, user) pair |
| reserve_pool_size / timeout | 2 / 3 s | +2 if a client waits > 3 s |
| max_db_connections | **10** | hard cap of backends **per database** → per-tenant DB fairness |
| max_user_connections | 150 | cap per role (`odoo_web` = all web tenants) |
| max_client_conn | 2000 | client sockets |
| min_pool_size | 0 | idle tenants keep 0 backends |
| server_idle_timeout | 60 s | idle backends closed after 60 s → **dynamic release already works** |
| max_prepared_statements | 200 | PgBouncer ≥1.21 prepared-statement tracking |
| auth | scram via `auth_query` (`pgbouncer_get_auth`) | good |
| TLS | client side required | good; server side (bouncer→PG) is the Docker network |
| query_wait_timeout / query_timeout / idle_transaction_timeout | not set (defaults 120 s / 0 / 0) | add idle_transaction_timeout |
| listen | `0.0.0.0`, published `0.0.0.0:6432` | **exposed to Internet** |

*Live pool usage (`SHOW POOLS/STATS`) was not read:* the admin console needs the `postgres` admin password, which was not used. Recommend enabling a stats user for the exporter (§11).

**Who uses it [V]:** `odoo_web` and `odoo_trial` (port 6432). `odoo_gevent` and `odoo_worker` connect directly to 5432.

**Transaction pooling vs Odoo:**

| Feature | Odoo usage | Safe in transaction mode? |
|---|---|---|
| Prepared statements | psycopg2 does not use server-side prepare | yes |
| Temporary tables | rare, created and dropped inside one transaction | yes if in one transaction |
| Session `SET` | Odoo sets isolation per transaction (`BEGIN ISOLATION LEVEL …`) | yes |
| Advisory locks | `pg_try_advisory_xact_lock` (transaction-scoped) in some modules | yes; **session-level** advisory locks would break |
| LISTEN/NOTIFY | bus / websocket (`odoo_gevent`) | **no** → correctly kept on direct 5432 |
| Server-side named cursors | not used in normal HTTP flows | avoid |
| Cron | `FOR UPDATE SKIP LOCKED` inside transactions; long cursors | kept on direct 5432 (correct) |

Conclusion: the current split (HTTP via PgBouncer, bus + cron direct) is the correct one. Months of production on this setup support it **[V: in use]**; add a smoke test for any custom module that uses session-level locks.

**Client vs backend connections.** 2000 client sockets can map to only ~150 real Postgres backends; a client holds a backend only during a transaction. This is exactly the "shared pool": idle tenants cost 0 backends after 60 s, active tenants borrow up to 10.

**Recommended (derived from this hardware, not arbitrary):**
- Web tier max concurrent transactions = HTTP workers (target 12–16, §9) → backends needed ≈ 16 + trial 4 + reserve. Keep `max_user_connections` (odoo_web) ≈ 60–80, `max_db_connections` 8–10 (one tenant ≤ ~50–60 % of the web pool), `default_pool_size` 4–5.
- Postgres `max_connections` 200 (covers bouncer 80 + direct cron/bus/backups/admin ~40 + margin).
- Add `idle_transaction_timeout = 60`, `query_wait_timeout = 30` (fail fast instead of piling up), `stats_period = 60`.

---

## 7. Nginx and Traffic Management Audit

| Area | Finding [V] |
|---|---|
| Virtual hosts | main domain (`msolutions-eg.com`, `www`) → control DB `msolutions`; wildcard `~^(?<dbname>.+)\.msolutions-eg\.com$` for tenants |
| Tenant gate | `map $host` lists generated by `update_tenant_list.sh` (timer `odoo-tenant-sync`); unknown hosts → custom 404 |
| Upstreams | `odoo_servers` (odoo_web:8069, keepalive 64), `odoo_trial_servers`, `odoo_websocket` (8072) — **one server each**, no `max_fails`, no `proxy_next_upstream` tuning |
| Load balancing | none needed today (single backend); ready for more `server` lines |
| Timeouts | connect/send/read 600 s globally; websocket 86400 s |
| Limits | `client_max_body_size 200M`; **no `limit_req`, no `limit_conn`** |
| TLS | Let's Encrypt wildcard/SAN cert, TLS 1.2/1.3, HSTS, nosniff, SAMEORIGIN; HTTP/2 on |
| Compression | gzip on (level 6) |
| Static | `/web/static/` cached `expires max` |
| Trial banner | `sub_filter` injection, uncompressed upstream only for trials |
| DNS | upstream names resolved at start → container restart changes IP → 502 for all (documented incident, error log 2026-12-11 14:17–14:26 shows `connect() failed` on websocket) |
| Logs | `access.log` 321 MB since July, no logrotate; **78 % of the last 200k requests are 404 bot scans** |
| Health checks | passive only |
| `worker_connections` | 1024 (each websocket = 2 conns → ~500 live tabs) |

**Answer: can Nginx spread traffic over several Odoo replicas?** Yes — add `server` lines to `odoo_servers` (with `least_conn`), or let a Kubernetes Service do it. **Do not add a second LB layer** (HAProxy *and* Nginx *and* Ingress). Recommendation: keep Nginx as the single edge now; if Kubernetes is adopted, Nginx becomes the Ingress controller (ingress-nginx) or Gateway API implementation (e.g. NGINX Gateway Fabric / Envoy Gateway) carrying the same maps. A cloud LB is unnecessary on single-VPS hosting.

---

## 8. Current Bottlenecks and Risks

| # | Item | Severity | Evidence |
|---|---|---|---|
| R1 | SSH password login on both hosts (DB ports: already filtered by DOCKER-USER, see correction) | **High** | auth.log failed attempts |
| R2 | 4 shared HTTP workers, no per-tenant cap | **High** | `workers = 4`, no `limit_conn` |
| R3 | No PITR, no replica, single DB host | **High** | `archive_mode=off`, no replication |
| R4 | DB disk ~130–150 tenants | **High** (at growth) | load test **[L]**, 62 GB free |
| R5 | 1 cron thread for all tenants | Medium (grows) | `max_cron_threads = 1` |
| R6 | No query/tenant observability | Medium | no pg_stat_statements, no metrics |
| R7 | `limit_time_real 1200 s`, proxy timeouts 600 s | Medium | configs |
| R8 | Upstream IP caching → 502 on restart | Medium | error log, handoff note |
| R9 | Unrotated logs (550 MB+), bot noise | Low | file sizes, 404 stats |
| R10 | `max_connections 500` on 8 GB | Low now | pg_settings |
| R11 | Archived tenant `noveen__old_*` still routed | Low | tenants.conf |
| R12 | Redis running unused, MinIO purpose unclear | Low | keyspace empty |

---

## 9. Multi-Tenant Resource Sharing Strategy

Principle: **one shared pool per layer, with per-tenant ceilings, never per-tenant reservations.**

| Layer | Shared pool | Per-tenant ceiling (fairness) | Idle behaviour |
|---|---|---|---|
| Edge (Nginx) | all requests | `limit_conn tenant` (concurrent requests per Host) + `limit_req` per Host and per IP | nothing held |
| Odoo HTTP | N prefork workers in 2 classes: *interactive* and *heavy* | a tenant may hold at most ~40–50 % of interactive workers and ~1–2 heavy workers | worker serves others; registry stays cached |
| Cron | K cron threads | Odoo processes one job batch per DB per loop; add per-job time limits | no jobs → no load |
| DB connections | PgBouncer → ~80 backends | `max_db_connections` per DB | 0 backends after 60 s |
| Postgres CPU/IO | one instance | `statement_timeout` per role/pool, pg_stat_statements alerts | nothing held |

**Which technologies give fairness vs only scale:**

| Technology | Gives per-tenant fairness? | What it really does |
|---|---|---|
| K8s HPA | **No** | adds pods when average CPU/metric is high; a single noisy tenant still fills every pod |
| K8s VPA | No | resizes pods |
| Requests/limits, PriorityClass | No (per pod, not per tenant) | isolates *services* (web vs cron vs DB), not tenants |
| Cluster Autoscaler | No | adds nodes (cloud only; not useful on fixed VPS) |
| KEDA | No by itself | scales on queue/metric (useful for cron/queue workers) |
| Queue-based scheduling | **Yes, if the queue is per tenant** (round-robin/WFQ dequeue) | for background jobs |
| Tenant-aware rate limiting (Nginx `limit_req` keyed on `$host`) | **Yes** | caps request rate per tenant |
| Per-tenant concurrency (Nginx `limit_conn` keyed on `$host`) | **Yes** — the key control for Odoo | caps workers one tenant can occupy |
| Workload isolation by request class | **Yes** | reports/exports cannot starve clicks |
| PgBouncer `max_db_connections` | **Yes (DB layer)** | caps backends per tenant |
| Postgres `statement_timeout` per pool | Partly | bounds runaway queries |

So: fairness comes from **Nginx limits + request-class pools + PgBouncer caps**; HPA/KEDA only add capacity on top.

```mermaid
flowchart TB
  subgraph EDGE[Nginx edge]
    L1[limit_req per host + per IP]
    L2[limit_conn per host]
    CL{request class}
  end
  L1 --> L2 --> CL
  CL -->|clicks, RPC| IP[Interactive pool<br/>12 workers, time limit 120 s]
  CL -->|/report, /web/export, /web/binary big| HP[Heavy pool<br/>3 workers, time limit 900 s]
  CL -->|/websocket| GV[gevent]
  IP --> PB[PgBouncer<br/>max_db_connections per tenant]
  HP --> PB
  PB --> PG[(PostgreSQL<br/>statement_timeout per role)]
```

---

## 10. Fair Resource Allocation Architecture

**Phase-1 implementation on Docker Compose (no Kubernetes needed):**

1. **Bigger shared pool.** Interactive `odoo_web` → 12 workers (8 cores; rule of thumb 2×CPU, minus room for gevent/cron/engine); RAM ≈ 12 × 0.4–0.6 GB = 5–7 GB, well inside 24 GB. `limit_time_real 120`, `limit_time_cpu 90`.
2. **Heavy pool.** New container `odoo_heavy` (same image/config) with 3 workers, `limit_time_real 900`. Nginx routes `^/report/`, `^/web/export/`, `^/web/content/.*download`, `/xmlrpc` and `/json/2` bulk API to it.
3. **Per-tenant concurrency cap.**
   ```nginx
   limit_conn_zone $host zone=tenant_conn:10m;
   limit_req_zone  $host zone=tenant_rps:10m rate=20r/s;
   limit_req_zone  $binary_remote_addr zone=ip_rps:10m rate=10r/s;
   # in location / :
   limit_conn tenant_conn 6;      # ≤ 50 % of 12 interactive workers
   limit_req  zone=tenant_rps burst=60 nodelay;
   limit_req  zone=ip_rps burst=30 nodelay;
   limit_conn_status 429; limit_req_status 429;
   ```
   Values are a starting point to validate with the load test (§19). Static assets (`/web/static/`) are excluded.
4. **Dynamic weighting (later, §9 manager):** the generated `tenants.conf`-style maps can carry a per-tenant class (`small`/`standard`/`heavy`) mapped to different `limit_conn` zones — weights per plan, still from one shared pool.
5. **DB layer:** `max_db_connections 8`, `statement_timeout '120s'` on `odoo_web` (`ALTER ROLE`), a separate role/pool `odoo_heavy` with `600s`.

**How fairness and elasticity coexist:** a lone active tenant can use up to its cap (50 % of the pool) immediately; when 10 tenants are active, each gets what it asks for because the sum of real demand is far below the pool; when demand exceeds the pool, Nginx queues/429s only the tenants above their cap. Goal = equal *latency targets*, not equal CPU.

```mermaid
sequenceDiagram
  participant A as Tenant A (heavy)
  participant B as Tenant B (light)
  participant N as Nginx (limit_conn host=6)
  participant W as 12 shared workers
  A->>N: 10 parallel requests
  N->>W: 6 admitted
  N-->>A: 4 delayed / 429
  B->>N: 1 request
  N->>W: admitted (6 workers still free)
  W-->>B: normal latency
```

---

## 11. Idle Tenant / Dynamic Resource Management

| Resource | Can it "sleep"? | Current behaviour | Recommendation |
|---|---|---|---|
| Tenant database | **No — keep online** | always online | keep; it costs only disk + cache |
| Postgres backends | Yes | released after 60 s by PgBouncer | keep |
| Odoo worker | Shared, never per tenant | idle tenants use none | keep |
| Odoo registry in worker RAM | Evicted by LRU / recycle | reloaded on next request (~1–5 s **[A]**) | size `limit_memory_soft` for hot set; pre-warm active tenants after deploy |
| Crons | Yes | run for every DB | detect idle tenants (no login 14 days) → disable non-essential crons (mail fetch, digests) via the manager; re-enable on first login (automatic, one RPC) |
| Websocket | Yes | only open tabs | keep |
| Filestore | n/a | disk | keep |

```mermaid
stateDiagram-v2
  [*] --> Active
  Active --> Idle: no request 30 min
  Idle --> Dormant: no login 14 days
  Idle --> Active: request (served instantly by shared worker)
  Dormant --> Active: request (registry load 1-5 s, crons re-enabled)
  Active --> Heavy: > cap / p95 over target
  Heavy --> Throttled: sustained over cap
  Throttled --> Active: load back under cap
```

No container is ever created or destroyed per tenant, so there is no container cold start; the only warm-up is the Odoo registry, which pre-warming hides.

---

## 12. Kubernetes Architecture Proposal

**When:** after Phases 1–3, when one web host is no longer enough or you need rolling deploys across nodes. On fixed VPS use **k3s** (lightweight, open source); Cluster Autoscaler only works with a cloud provider API.

| Component | Odoo | PostgreSQL |
|---|---|---|
| Deployment | interactive, heavy, gevent, cron (separate Deployments) | — |
| StatefulSet / operator | — | CloudNativePG (if DB moves into K8s) |
| Service / Ingress | ingress-nginx with the same tenant maps | ClusterIP for PgBouncer (CNPG Pooler) |
| HPA | interactive & heavy on CPU + in-flight requests (Prometheus Adapter) | no |
| VPA | recommendation mode only | no |
| KEDA | cron/queue workers on job backlog | no |
| PV / StorageClass | RWX volume for filestore + sessions (NFS/Longhorn RWX) or S3 attachments | local NVMe PVs (CNPG) |
| Probes | startup `/web/health` (long), readiness `/web/health`, liveness on process | operator-managed |
| PDB | minAvailable 1 per pool | operator-managed |
| Anti-affinity | spread web replicas over nodes | primary/replica on different nodes |
| Requests/limits | requests = steady RSS, limits = `limit_memory_hard` × workers | guaranteed QoS |
| PriorityClass | web > cron > engine | DB highest |
| ResourceQuota / NetworkPolicy | per namespace; DB reachable only from web namespace | same |
| Secrets | Sealed Secrets or External Secrets + SOPS | same |

```mermaid
flowchart TB
  I[Ingress-nginx<br/>tenant maps + limits] --> SI[Svc interactive] --> DI[Deploy odoo-interactive<br/>HPA 2..6]
  I --> SH[Svc heavy] --> DH[Deploy odoo-heavy<br/>HPA 1..3]
  I --> SG[Svc gevent] --> DG[Deploy odoo-gevent x2]
  DC[Deploy odoo-cron<br/>KEDA on due jobs]
  DI & DH & DC & DG --> RWX[(RWX filestore)]
  DI & DH --> POOL[PgBouncer / CNPG Pooler]
  DG & DC --> PGS[(Postgres primary)]
  POOL --> PGS
  PGS --> PGR[(Replica)]
  HPA[HPA via Prometheus Adapter] -.-> DI
  HPA -.-> DH
```

**Self-healing.** K8s recovers: crashed containers, failing liveness, lost node (reschedules stateless pods), rolling bad pods out of Service via readiness. It does **not** recover: a corrupted DB, a bad migration, a full disk, filestore loss, or a hung cron inside a live process (keep the existing cron watchdog logic as a liveness probe on "last cron heartbeat").

---

## 13. Database High Availability Architecture

Today: single instance, daily dumps. Target in order:

1. **WAL archiving + PITR (no new servers):** pgBackRest or WAL-G to B2/MinIO, `archive_mode=on`, weekly full + daily diff + continuous WAL → RPO ≈ minutes, restore any second. Encrypt the repo.
2. **Streaming replica** on a second DB VPS (async; `wal_level=replica` is already set) — read-only use for reports later.
3. **Automatic failover:** *outside K8s* Patroni + etcd (3 small nodes) + PgBouncer/HAProxy pointing at the leader; *inside K8s* CloudNativePG (operator handles failover, backups to S3, PITR).

| Option | Pros | Cons |
|---|---|---|
| Patroni on VMs | mature, keeps DB on dedicated disks | needs etcd (3 nodes), more ops |
| CloudNativePG | declarative, built-in backup/PITR/pooler | DB depends on K8s storage reliability; local PVs tie pods to nodes; you must test node-loss and restore drills |
| Manual replica + runbook | simplest | minutes of downtime, human needed |

Recommendation: step 1 now, step 2 in Phase 5, Patroni if DB stays on VMs; CNPG only once the K8s cluster has proven, monitored local-NVMe storage and a tested restore. **Never move DBs into K8s without a successful PITR restore drill from the new backup system first.**

```mermaid
flowchart LR
  APP[Odoo pools] --> BX[PgBouncer]
  BX --> VIP{Leader endpoint}
  VIP --> P1[(Primary)]
  P1 -->|streaming WAL| P2[(Replica)]
  P1 -->|archive WAL + base backups| S3[(B2 / MinIO<br/>encrypted, object-lock)]
  PAT[Patroni + etcd x3] -.->|health + promote| P1
  PAT -.-> P2
```

---

## 14. Zero-Downtime Deployment Strategy

Current: push to `main` → GitHub Action pulls on server and restarts Odoo; per-tenant `-u` run by hand/Action.

Target flow:
1. Developer pushes → CI runs module tests on a temp DB (as the repo already does locally).
2. CI builds image `odoo-ms:<git-sha>` (Odoo 19 + addons baked in, no bind-mounted code) → pushes to a registry (GHCR).
3. **Pre-deploy backup**: PITR marker (or dump of affected tenants).
4. **DB migration job**: `odoo -u <modules> -d <tenant>` for each tenant, in batches, while old pods keep serving. Only **backward-compatible** changes in the same release (add columns/tables, never drop/rename in the same release — expand/contract).
5. Rolling update (Compose: start `odoo_web_new`, health-check, switch Nginx upstream, drain old; K8s: `maxUnavailable 0, maxSurge 1`).
6. Readiness passes → traffic moves; old pods get `terminationGracePeriod` ≥ longest request.
7. Rollback = previous image tag. **Rollback of code does not undo schema**: because migrations are expand-only, old code still runs on the new schema; destructive cleanups go in a later release. Last resort: PITR to the pre-deploy marker (per-cluster, so prefer per-tenant dump for one bad tenant).

```mermaid
flowchart LR
  G[git push] --> CI[CI tests] --> IMG[build image sha] --> REG[(registry)]
  REG --> BK[pre-deploy backup]
  BK --> MIG[migrate tenants in batches]
  MIG --> RU[rolling update]
  RU --> RD{readiness OK?}
  RD -->|yes| SW[traffic to new, drain old]
  RD -->|no| RB[rollback image]
```

---

## 15. Monitoring and Observability Architecture

Stack (all open-source, self-hosted on the web host or a small third VPS): **Prometheus + Grafana + Alertmanager + Loki (+ Promtail/Alloy)**; OpenTelemetry later for traces.

| Source | Exporter | Tenant attribution |
|---|---|---|
| Nginx | JSON access log with `$host`, `$request_time`, `$upstream_response_time`, `$status` → Loki; nginx-prometheus-exporter (or VTS module) | `$host` = tenant → RPS, p95/p99, 429s per tenant (cheap: log-based) |
| Odoo | log of `werkzeug` lines (time, query count, query time per request, DB name already in the log prefix) → Loki → metrics via LogQL / recording rules | per DB |
| PgBouncer | pgbouncer_exporter (stats user) | per DB pools, wait time |
| PostgreSQL | postgres_exporter + `pg_stat_statements` (by `dbid`) | per DB query time/calls |
| Hosts | node_exporter; cAdvisor | per container |
| Backups/cron | existing scripts push to Pushgateway | per job |

Overhead control: no per-request tracing at first; tenant metrics come from logs that already exist (Nginx + Odoo werkzeug line), aggregated per minute; `pg_stat_statements.max = 5000`.

```mermaid
flowchart LR
  NX[Nginx JSON logs] --> AL[Alloy / Promtail] --> LK[(Loki)]
  OD[Odoo logs] --> AL
  NE[node_exporter] --> PR[(Prometheus)]
  CA[cAdvisor] --> PR
  PE[postgres_exporter] --> PR
  BE[pgbouncer_exporter] --> PR
  LK -->|recording rules| PR
  PR --> GF[Grafana]
  LK --> GF
  PR --> AM[Alertmanager] --> TG[Telegram / webhook]
  PR --> TRM[Tenant Resource Manager]
```

---

## 16. SaaS Admin Dashboard Design

> Detailed, code-verified version (existing screens, menus, wireframes, data models, integrations, permissions): see `SAAS_UI_UX_AND_INFRASTRUCTURE_MANAGEMENT_REPORT.md` §3–§11. The outline below is the summary.

Build it **inside the existing `msolutions_saas` app** (control DB) for tenant data and actions, embedding Grafana panels for time series — no second admin system.

**A. Global overview** — KPI row: total / active (req in 30 min) / idle / dormant tenants; RPS; p50/p95 latency; 5xx and 429 rate; web CPU & RAM; DB CPU & RAM; PG backends / max; PgBouncer pool use & client wait; disk free (both hosts); last backup age; health status lights; current scaling/throttling events.

**B. Services** — two cards, *Web Service* and *Database Service*: status, instances (containers/pods), capacity (workers busy/total, backends used/cap), CPU/RAM, connections, request volume, p95, errors, scaling events, last deploy.

**C. Tenants** — searchable table: name, DB, plan, web pool, DB cluster, status badge (Active / Idle / Heavy / Throttled / Unhealthy / Trial / Suspended), active requests, DB backends, CPU-seconds 1 h, p95, last activity, size (DB+filestore), performance score (0–100 = share of requests under target latency). Row actions: maintenance, throttle class, move cluster, backup now, restore.

**D. Infrastructure** — per component pages: Odoo pools, PostgreSQL, PgBouncer, Nginx, nodes/pods (when K8s), storage, network.

**E. Resource allocation** (key screen) — stacked area of busy workers by tenant (top 10 + "others"); gauge of pool used vs free; list of tenants at/over cap; contention timeline (429s, queue wait); "decision log" table: time, tenant, signal, rule, action, reverted at.

**F. Deployments** — current/previous image, status, per-tenant migration progress, failed probes, rollback button, history.

**G. Alerts & incidents** — open alerts with severity, acknowledge, linked runbook, timeline.

## 17. Tenant Management UI/UX

> Page-level wireframes and states: `SAAS_UI_UX_AND_INFRASTRUCTURE_MANAGEMENT_REPORT.md` §7.

Tenant profile page (tabs):
- **Overview:** status, plan, cap class, cluster, size, last activity, score.
- **Usage:** 24 h / 7 d / 30 d charts — requests, p95, workers held, CPU-seconds, DB time.
- **Database:** size trend, top 10 queries (pg_stat_statements for that DB), backends, locks.
- **Errors:** 5xx/429 counts, last Odoo tracebacks (Loki link).
- **Activity timeline:** logins, deploys/migrations, backups, throttling decisions, plan changes.
- **Allocation:** current caps (concurrent, RPS, DB backends, timeouts) with "why" from the decision log.
- **Alerts:** open/closed for this tenant.

```mermaid
flowchart LR
  REQ[https://tenant.msolutions-eg.com] --> MAP{Nginx host maps}
  MAP -->|unknown| E404[404 page]
  MAP -->|maintenance| E503[503]
  MAP -->|over quota| E402[402]
  MAP -->|trial expired| E403[403]
  MAP -->|trial| TR[odoo_trial]
  MAP -->|active| WB[odoo_web]
  WB --> DBF[dbfilter ^%d$ -> DB 'tenant']
  DBF --> PGB[PgBouncer pool 'tenant'] --> DB[(tenant DB)]
```

---

## 18. Security and Isolation

| Area | Today [V] | Action |
|---|---|---|
| DB network exposure | 5432 + 6432 on 0.0.0.0, ufw off | bind/publish to the web host only: Docker `DOCKER-USER` iptables allow 95.111.249.129 (and admin VPN) → drop rest; or WireGuard tunnel between hosts and publish on the tunnel IP |
| pg_hba | trust on localhost (inside container), md5 for Docker subnet, hostssl for web IP | change Docker subnet rule to `scram-sha-256`; keep hostssl |
| Superusers | `odoo`, `odoo_admin` both login | keep one break-glass superuser, disable login on the other; web tier already non-owner (good) |
| Tenant selection | dbfilter by Host + `list_db=False` + DB manager blocked | good; add test that a forged Host of an unlisted DB is rejected (Nginx 404) |
| Secrets | in `config/*.conf` and compose env on disk | move to root-only files (`chmod 600`), later Docker/K8s secrets + SOPS; rotate `admin_passwd` |
| Containers | official images, no caps dropped (engine is hardened) | read-only root FS where possible, `no-new-privileges`, non-root user (Odoo image already runs as `odoo`) |
| Backups | restic + B2 Object Lock | confirm encryption key escrow; add DB WAL archive encryption |
| Admin access | SSH root with password | SSH keys only, disable password auth, fail2ban |
| Edge | HSTS, nosniff, frame options | rate limiting + bot blocking for `/.env`, `/wp-*`, etc. |

Cross-tenant data access is prevented by one DB per tenant + dbfilter; the main residual risk is credential reuse (`odoo_web` can CONNECT to every tenant DB — inherent to shared workers and acceptable; protect its password).

---

## 19. Performance Testing Strategy

Tools: **k6** (HTTP, JSON-RPC scenarios, thresholds in code) as primary; **Locust** if Python-scripted Odoo flows are easier; **pgbench** with custom Odoo-like SQL for DB-only tests; JMeter not needed. Reuse the existing load-test harness for provisioning.

**Objectives (initial SLOs):** interactive p95 < 800 ms, p99 < 2 s; heavy p95 < 30 s; 5xx < 0.1 %; 429 only for tenants above cap; DB query p95 < 50 ms; recovery (replica/pod loss) < 60 s; CPU < 70 % at peak.

| # | Scenario | Pass criteria |
|---|---|---|
| 1 | 100 tenants normal (5 users each, think time 5–15 s) | SLOs met |
| 2 | 100 tenants mixed (10 % heavy, 60 % light, 30 % idle) | light tenants' p95 unchanged ±10 % vs #1 |
| 3 | 1 tenant floods (50 parallel) | that tenant gets 429/queue; others' p95 within ±15 % |
| 4 | 5 tenants heavy SQL reports | heavy pool saturates; interactive p95 OK; statement_timeout kills runaway |
| 5 | Spike ×5 users in 60 s | no 5xx; latency recovers < 2 min |
| 6 | Kill one Odoo replica/container | < 1 % failed requests, recovery < 60 s |
| 7 | Primary DB failure (Phase 5) | failover < 60 s, no data loss beyond RPO |
| 8 | PgBouncer exhaustion | clients wait then fail fast (`query_wait_timeout`), no Postgres overload |
| 9 | Deploy under load | zero 5xx |
| 10 | Dormant tenant first request | < 5 s first, < 800 ms after |

**Detecting noisy-neighbor impact:** run each scenario twice — "control" (victim tenants alone) and "treatment" (with the aggressor) — and compare victims' p95/p99 and error rate; a difference above the tolerance = isolation failure. In production, alert when a tenant's p95 rises while its own request volume is flat and another tenant's worker share is > cap.

---

## 20. Recommended Technology Stack

| Need | Choice | Note |
|---|---|---|
| Edge / LB | Nginx (current) → ingress-nginx later | one LB layer only |
| App | Odoo 19 prefork, pools: interactive / heavy / gevent / cron | open source |
| Fairness | Nginx `limit_conn`/`limit_req` per `$host`, request-class routing, PgBouncer caps | free |
| DB | PostgreSQL 16, PgBouncer | free |
| Backups/PITR | pgBackRest or WAL-G + B2 (existing) | B2 is paid per GB (cheap) |
| HA | Patroni + etcd (VMs) or CloudNativePG (K8s) | free |
| Orchestration (later) | k3s | free; Cluster Autoscaler needs a cloud API (paid infra) |
| Shared files (multi-node) | NFS or Longhorn RWX; or S3 attachments on MinIO | MinIO already deployed |
| Monitoring | Prometheus, Grafana, Alertmanager, Loki, exporters | free, self-hosted |
| Load testing | k6, pgbench | free |
| Secrets | SOPS + age, Sealed Secrets/External Secrets in K8s | free |
| Admin UI | `msolutions_saas` + embedded Grafana | existing |

---

## 21. Implementation Roadmap

### Phase 1 — Current infrastructure optimization (1–2 weeks)
- **Objectives:** close exposure, remove the 4-worker bottleneck, stop runaway requests.
- **Changes:** DB host firewall (DOCKER-USER allow-list) / WireGuard; hba scram; one superuser; Odoo interactive 12 workers + heavy pool 3; Nginx per-host `limit_conn`/`limit_req`, bot blocks, `resolver 127.0.0.11 valid=10s` with variable upstreams (no more 502 on restart), JSON log format, logrotate; `limit_time_real 120` interactive; PG `statement_timeout` per role, `idle_in_transaction_session_timeout 60s`, `max_connections 200`, `jit off`, `effective_cache_size 5GB`; PgBouncer `idle_transaction_timeout`, `query_wait_timeout`; `max_cron_threads 2`; grow DB disk; remove unused Redis or document its purpose; drop routing for `noveen__old_*`.
- **Dependencies:** maintenance window for PG restart (settings needing restart: `max_connections`, `shared_preload_libraries`).
- **Risks:** too-low caps cause 429 for legit bursts → start lenient, log-only (`limit_req_dry_run on`) for a week.
- **Benefits:** 3× concurrency, one tenant can't block all, DB no longer Internet-reachable.
- **Testing:** scenarios 1–3, 5 on a staging copy; port scan from outside.

### Phase 2 — Monitoring & observability (1–2 weeks)
- Prometheus/Grafana/Loki/Alertmanager, exporters, `pg_stat_statements`, `track_io_timing on`, `log_min_duration_statement 1000`; tenant dashboards; alerts to Telegram (backup script already has a Telegram chat id).
- Risk: disk/RAM of the stack (~1–2 GB RAM) — fine on web host. Test: alerts fire in drills.

### Phase 3 — Resource fairness (2–3 weeks)
- Plan-based cap classes in generated Nginx maps; per-tenant cron policy for dormant tenants; heavy-route list tuned from data; decision log in `msolutions_saas`.
- Depends on Phase 2 data. Test: scenarios 2–4, 10.

### Phase 4 — Kubernetes migration (4–8 weeks, only when a 2nd web node is needed)
- k3s (3 nodes), image-based deploys from CI, RWX filestore or S3 attachments, ingress-nginx with the same maps, HPA on custom metrics, PDBs, NetworkPolicies, Sealed Secrets.
- Risks: storage, session/filestore migration, team learning curve. Test: 6, 9 + full rehearsal on staging.

### Phase 5 — Database HA (2–4 weeks; WAL archiving part can start in Phase 1)
- pgBackRest/WAL-G PITR, replica, Patroni (or CNPG if K8s storage is proven), quarterly restore drills.
- Risk: misconfigured archive filling disk — monitor. Test: 7, PITR drill.

### Phase 6 — Intelligent SaaS management (4–6 weeks)
- UI steps UI-0…UI-6 are detailed in `SAAS_UI_UX_AND_INFRASTRUCTURE_MANAGEMENT_REPORT.md` §12 (UI-0 to UI-3 can start now, before any infra change).
- Tenant Resource Manager service: reads Prometheus, classifies tenants (active/idle/dormant/heavy), adjusts cap classes and cron policies via Nginx map regeneration + reload (already the pattern of `update_tenant_list.sh`), writes decisions to `msolutions_saas`; dashboard screens of §16–17; suggestions for moving heavy tenants to another cluster (human approves).
- Risk: feedback loops → hysteresis (e.g. 10 min over cap before throttle, 30 min under before release), max one change per tenant per 10 min, manual override.

```mermaid
flowchart LR
  P1[Phase 1<br/>secure + pools + limits] --> P2[Phase 2<br/>observability]
  P2 --> P3[Phase 3<br/>fairness classes]
  P1 --> P5a[WAL archiving]
  P3 --> P4[Phase 4<br/>k3s when needed]
  P5a --> P5[Phase 5<br/>replica + failover]
  P3 --> P6[Phase 6<br/>Tenant Resource Manager]
  P4 -.optional.-> P6
```

---

## 22. Cost and Infrastructure Considerations

Hosts look like Contabo-class VPS (hostnames `vmi…`) **[A]**; costs below are relative.
- **Now → 150 tenants:** same web host (ample: 24 GB, 8 cores, 3.3 GB used); DB host is the constraint → upgrade to 8 vCPU / 16–32 GB / 200+ GB NVMe, or add disk. +1 small VPS for monitoring (optional; can live on web host).
- **HA:** +1 DB VPS (replica), +3 tiny etcd nodes (or co-locate etcd on web/DB hosts + monitoring box).
- **K8s:** 3 nodes minimum for a meaningful control plane/HA; until load needs them it mostly adds cost and ops time.
- **Storage:** B2 ~ cents per GB/month; WAL archives add 1–3× DB size depending on retention.
- **Paid/limited tools to note:** Cluster Autoscaler (needs a cloud provider), cloud LBs (not needed), Grafana Cloud (avoid; self-host).

## 23. Risks, Limitations, and Trade-offs

- **Shared Odoo tier = logical isolation only.** Caps reduce, but do not eliminate, interference (CPU of a running request can't be preempted). Physical isolation (dedicated pool per tenant) is reserved for exceptional customers and contradicts the default "shared pool" goal.
- **Caps can hurt legitimate bursts** (month-end close). Mitigate with plan-based classes and burst allowances.
- **Lower `limit_time_real`** can break very long legitimate operations → heavy pool exists for that.
- **More workers = more DB connections** — PgBouncer caps make this safe.
- **K8s adds complexity** (storage, networking, upgrades) without solving fairness by itself.
- **CNPG puts data durability on K8s storage**; only with tested local PVs + off-cluster backups.
- **Measurements here are a single snapshot** on a lightly loaded platform (2 active tenants); capacity numbers for 100–500 tenants are extrapolations until Phase 2 data and §19 tests exist.
- Not inspected: PgBouncer live pool stats (no admin credential used), restic repository contents, MinIO usage, DNS/registrar, GitHub Action internals.

## 24. Final Architectural Recommendation

Keep the architecture you have — **one shared Odoo worker pool, one database per tenant, PgBouncer in transaction mode with per-database caps** — because it already gives instant availability for idle tenants and zero per-tenant reservation. Make it *fair* and *safe* rather than replacing it:

1. **This week:** close ports 5432/6432 to everything except the web host; one superuser; SSH keys.
2. **Next:** 12 interactive + 3 heavy workers, Nginx per-tenant `limit_conn`/`limit_req`, shorter interactive timeouts, DB `statement_timeout`, Nginx resolver fix, log rotation, bigger DB disk.
3. **Then:** Prometheus/Grafana/Loki with per-tenant metrics, WAL archiving with PITR, a streaming replica with Patroni.
4. **Then:** the Tenant Resource Manager inside `msolutions_saas` that tunes cap classes and cron policies automatically, with the dashboard in §16–17.
5. **Kubernetes (k3s) only when one web host is not enough**; when you go, use the same pools, the same Nginx maps as Ingress, HPA for capacity and Nginx/PgBouncer for fairness, and keep PostgreSQL on dedicated VMs (Patroni) unless CloudNativePG passes a full restore drill.

Result: an active tenant uses idle capacity immediately, an idle tenant holds nothing and answers instantly, and a noisy tenant hits its own ceiling instead of everyone else's latency.


---

## Implementation log — 2026-12-12 (applied to production)

| Item | Done | Verified |
|---|---|---|
| DB ports | already restricted to the web host by `DOCKER-USER` (no change needed) | TCP 5432/6432 closed from outside |
| SSH password login | **pending**: needs the owner's key on both hosts first (`ssh-copy-id`) | — |
| Odoo pools | `odoo_web` 4 → 12 workers (soft/hard 1.5/2.5 GB, 300/600 s); new `odoo_heavy` (3 workers, 1200 s) for `/report/`, `/web/export/`, `xlsx_report` | sites 200, report route served by `odoo_heavy` |
| Fairness | Nginx per-tenant `limit_conn` 8 (heavy 2), `limit_req` 40 r/s per tenant + 25 r/s per IP → 429 | config test + reload OK |
| 502 after restart | Nginx `resolver 127.0.0.11` + `server … resolve` upstreams | `odoo_web` restarted with no 502 |
| Bots | scanner paths closed with 444 | `/.env` → 444 |
| Logs | `/etc/logrotate.d/odoo-saas` (daily, 14, 200 MB) for nginx/Odoo/engine | forced first rotation |
| Access log | format `saas` with host + request time | — |
| Per-tenant traffic | `/opt/scripts/tenant_traffic.py` + `odoo-tenant-traffic.timer` (5 min) → `tenant_traffic.json` | JSON readable inside Odoo container |
| PostgreSQL | `max_connections` 200, `effective_cache_size` 5 GB, `jit` off, `pg_stat_statements`, `track_io_timing`, slow-query log 2 s; `odoo_web`: `statement_timeout` 20 min, `idle_in_transaction_session_timeout` 5 min | DB back in 3 s |
| PITR | WAL archiving (gzip) to `/opt/docker/wal_archive`, nightly `pg_basebackup` (`pg-basebackup.timer` 01:15 UTC, keep 3, WAL pruned) | **restore test passed** in an isolated container: sameh/sidi row counts equal to live |
| Pre-deploy gate | `/opt/scripts/predeploy_backup.sh` (dump + filestore + sha256 + restore test into quarantined `vfy_pre_*` + restic B2 upload + registry record) called by `deploy.yml`; failure aborts the deploy | manual run OK (3 DBs, ~3.5 min) |
| Post-deploy check | `/opt/scripts/postdeploy_check.sh` (containers, nginx, PgBouncer, /web/health + /web/login per tenant, websocket, cron activity, 5xx) | passed on live |
| Restored copies | `saas_dbfilter` hides `vfy_*`/`rst_*` from Odoo; restores load into `rst_*`, are neutralized (crons + mail off) and only then renamed | unit tests |
| DB disk (item 5) | **needs the hosting provider**: resize the DB VPS disk (72 GB) before ~130 tenants | — |
| Not done | Prometheus/Grafana stack, DB replica (needs a second DB server), offsite copy of WAL/base backups (B2 credentials live on the web host only) | — |
| Found | DB host cron `backup_all.sh` (02:00) backs up nothing (old `client_%` naming); real backups are the web host restic chain | — |

### B2 Class B cap fix — 2026-12-12

**Problem.** The free B2 tier allows 2,500 Class B (read) transactions a day. The cap was reached every day at about 05:00 UTC. From then until midnight, every B2 read failed: the backup registry went stale and a deploy that ran late in the day aborted at its upload step (first deploy 23:52 UTC failed, the retry at 00:05 UTC passed).

**Cause.** The timer services run without `HOME`, so restic could not find a cache. Every run re-downloaded all snapshot files from B2. `backup_manifest.sh` ran `restic snapshots` on two repositories every 15 minutes, about 125 reads a run, which would have needed roughly 12,000 a day. Upload shape was not the problem: each tenant's filestore is already one `.filestore.tar.gz`, and uploads are Class A, which is free.

**Fix (applied live; the old copies are kept as `*.bak-<ts>`).**

| Change | Where |
|---|---|
| `export RESTIC_CACHE_DIR=/var/cache/restic`, seeded from `/root/.cache/restic` (verified honored under systemd with an empty `HOME`) | `/opt/scripts/backup.env` |
| Manifest timer changed from every 15 min to hourly; the manifest also refreshes after the nightly, manual and pre-deploy backups | `odoo-backup-manifest.timer`, `backup_tenants.sh`, `backup_now.sh` |
| `restic ls` removed from the pre-deploy gate. It now checks the snapshot id and file count from restic's `--json` summary against the local file count, and still aborts the deploy on mismatch | `predeploy_backup.sh` |
| Weekly restore test from B2: restore the newest nightly dump of one tenant, check it is complete and byte-identical to the local copy, alert on failure | `b2_restore_test.sh` + `odoo-b2-restore-test.timer` (Mon 01:00 UTC) |

**Expected.** Under 500 Class B reads a day. **How to confirm:** the manifest journal shows no `unreachable` after 05:00 UTC, and the Backblaze Caps & Alerts page shows the daily count.

**Backup health on 2026-12-12:**
- **Nightly backups:** every run from 2026-11-28 to 2026-12-12 succeeded, each with a saved B2 snapshot.
- **Local copies:** 8 days are kept. The latest dumps are complete and the latest filestore archives pass `gzip -t`.
- **Restore checks:** a sameh backup was restored and verified from the UI. A PITR restore test passed.
- **WAL archiving:** 248 files archived, 0 failed.
- **Base backups:** 2 nightly base backups kept.
- **Still open:**
  - The immutable `repo_locked` (Object Lock) repository is not configured. It needs a B2 application key with write-only rights and Object Lock.
  - WAL and base backups exist only on the DB host and have no offsite copy.

### Restore tests moved off the production DB server — 2026-12-12

All restore tests now run in a throw-away PostgreSQL container on the web host (`/opt/scripts/isolated_restore_check.sh`).

**The container:**
- No network.
- 1 CPU at low priority, 2 GB RAM, no swap.
- Runs one at a time and is deleted with its data afterwards.

**What a test checks:**
- The dump has its completeness marker.
- It loads with `ON_ERROR_STOP`, so any SQL error fails the test.
- The database is not empty.
- **Every** attachment the database references is present in the filestore.

**Who uses it:**
- The pre-deploy gate. It no longer creates `vfy_pre_*` databases; it also compares the table count with production.
- The Backups tab's **Verify** button. The host restores the backup in the container and returns the figures; the module never loads it into the DB server and fails if the host has no isolated check.
- "Restore to a new database" still creates a real database, by design.

**Tests on 2026-12-12:**
- **Nightly set, isolated:**

  | Database | Tables | Attachments | Missing | Time |
  |---|---|---|---|---|
  | msolutions | 597 | 475 | 0 | 23 s |
  | sameh | 528 | 462 | 0 | 26 s |
  | sidi | 679 | 848 | 0 | 29 s |

- **Failures it must catch, and did:** a truncated dump, a dump with an SQL error, and a filestore missing one file.
- **Pre-deploy stage on live data:** 3 databases in 1 m 34 s.
- **Verify request end-to-end through the real spool:** verified, staging deleted, 0 `vfy_`/`rst_` databases on the DB server.
- **Module tests:** 74 passed (3 new).
