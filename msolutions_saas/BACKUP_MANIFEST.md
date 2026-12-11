# Backup manifest contract

The backup **registry** (`saas.backup`) is read-only. The module never talks to
Backblaze B2 or restic, and no B2 credentials ever enter an Odoo container — if
Odoo is compromised, the attacker must not get a copy of every customer's data.

Instead, a small **host-side generator** (which holds the B2 creds, exactly like
`backup_tenants.sh`) writes a JSON manifest into the Odoo `data_dir`
(`/opt/odoo/filestore/backup_manifest.json` → the container reads it at
`/var/lib/odoo/backup_manifest.json`). The module only reads that file.

`backup_tenants.sh`, its systemd timer, and the B2 credentials are **not
touched**. The generator is a separate reader on its own timer.

## What the generator does (host, has creds)

1. Scan `/opt/backups/local/<date>/<tenant>.sql` + `.filestore.tar.gz`
   → source `nightly`, with sizes and dates.
2. Scan `/opt/odoo/filestore/pre_drop_backups/<tenant>_<ts>.*` → source `pre_drop`.
3. Read `/opt/backups/LAST_BACKUP_OK` / `LAST_BACKUP_FAILED`; parse the newest
   `/opt/backups/logs/backup-*.log` for per-tenant failures
   (`pg_dump FAILED for <T>`, `<T> dump too small`).
4. `restic snapshots --json` on **both** repos (daily + locked) to attach
   snapshot ids and mark `reached_b2`.
5. Write the manifest atomically (temp file + rename) to the data_dir.

Manual backups (Section 2) will register themselves directly; the generator
covers everything the nightly job produces.

## Manifest schema

```json
{
  "generated_at": "2026-09-11T08:00:00Z",
  "last_backup_ok": "2026-09-10T02:30:30Z",
  "last_backup_failed": "",
  "failed_tenants": ["acme"],
  "backups": [
    {
      "id": "nightly-brk-2026-09-10",
      "tenant": "brk",
      "date": "2026-09-10T02:30:00Z",
      "source": "nightly",
      "db_bytes": 4027381,
      "fs_bytes": 565022,
      "has_filestore": true,
      "local_path": "/opt/backups/local/2026-09-10/brk.sql",
      "reached_b2": true,
      "restic_snapshot_id": "abc12345",
      "restic_repo": "daily"
    }
  ]
}
```

- `id` — stable natural key; the module upserts on it. Entries that disappear
  from the manifest (expired locally, pruned from B2) are removed from the
  registry on the next sync.
- `source` — `nightly` | `manual` | `pre_drop`.
- `reached_b2` / `restic_snapshot_id` / `restic_repo` come from the host-side
  `restic snapshots`; the container never runs restic.

## Module side

- `saas.backup._sync_backups()` reads the manifest and rebuilds the registry.
- `ir.cron` **SaaS: sync backup registry** runs it every 30 min; the Backups
  menu also refreshes on open.
- `saas.tenant.backup_state` (ok / stale / failed / never, stale = 48h) is
  derived from the registry plus `saas_backup.failed_tenants`.

## Optional keys (19.0.20) — Odoo.sh-style Backups tab

All optional; an entry without them keeps working (fallbacks in brackets).

| Key | Meaning |
|---|---|
| `source` | adds `pre_update` (pre-deployment backup). Unknown values are read as `nightly`. |
| `backup_type` | `daily` \| `daily_remote` \| `pre_update` \| `manual` \| `pre_drop` [derived from `source` + local availability] |
| `local_available` | bool: the file is still on the server disk [nightly/pre_drop: true, manual: false]. Remote-only backups have a disabled Download, like Odoo.sh; Restore still works. |
| `branch` | git branch [`main`] |
| `odoo_version` | e.g. `19.0` [the running major version] |
| `git_sha` | full commit SHA of `msolutions_custom` at backup time (shown as 8 chars) |
| `comment` | free text |
| `deployment_ref` | CI run id / deployment id for `pre_update` backups |
| `checksum_db`, `checksum_fs` | sha256 of the dump and of the filestore tarball |

`verify_state` / `verified_at` are **module-owned** (set by Verify / Restore) and
never come from the manifest: a backup that was taken is not a backup that restores.

## Restore / verify / import contract (host side)

**Staging a backup** reuses `backup_restore.sh` unchanged: the module writes
`.backup_spool/restore_requests/r<ID>.json` with
`{id, tenant, staging_rel: "restore_staging/r<ID>", ref_key, source, date, snapshot_id}`;
the script stages `dump.sql` + `filestore/` there and writes
`.backup_spool/restore_results/r<ID>.json` `{id, status: ok|failed, message}`.
The `r` prefix keeps these apart from download requests (`<ID>.json`).
The module (cron, `odoo_provision` role) then creates a **new** database
(`CREATE DATABASE … TEMPLATE template0`), loads the dump with `psql`, copies the
filestore, verifies (tables, installed modules, users, `ir_attachment` vs files on
disk, recent attachments present, SQL errors = 0) and, for *Verify*, drops the
temporary `vfy_*` database. Staged files are removed afterwards (the host should
also sweep `restore_staging/` and `imports/` entries older than 1 day, since they
can be root-owned).

**Import Database**: the uploaded file is written to `imports/i<ID>/upload.<zip|sql|dump>`
and loaded by the module into a new database (no host step). Limit:
`ir.config_parameter` `msolutions_saas.import_max_mb` (default 2048). Zip must be an
Odoo backup (`dump.sql`, optional `filestore/`, `manifest.json` major version checked);
zip-slip paths are refused.

**Replace production** is never done by Odoo. The module writes
`.backup_spool/prod_restore_requests/<ID>.json`
`{id, tenant, ref_key, source, snapshot_id, date, requested_by, reason, steps}`
with `steps = backup_current, maintenance_on, restore, verify, switch, maintenance_off`.
A host runner (to be written) must do those steps in order and write
`.backup_spool/prod_restore_results/<ID>.json` `{id, status: ok|failed, message}`.
The operation stays *Waiting for the server* until then.

## Download links

Operator (`audience = internal`) links now require a logged-in **SaaS Developer**
session on top of the single-use 1-hour token (a leaked link alone is useless).
Customer links (`audience = customer`, for a terminated tenant who has no account on
the control plane) stay token-only, single-use and time-limited.

## Tenant activity (traffic file)

Host writes `<data_dir>/.tenant_status/tenant_traffic.json` (root-owned, read-only to
the container):
`{"generated_at": "…Z", "buckets": [{"host": "sameh.msolutions-eg.com", "ts": "2026-12-12T10:05:00Z", "requests": 12, "errors_5xx": 0, "avg_ms": 120, "p95_ms": 400}]}`
(5-minute buckets, UTC; tenant = first host label). The 5-min cron upserts it with one
`pg_stat_activity` / `pg_stat_database` sample per tenant into `saas.tenant.metric`
(90-day retention).
