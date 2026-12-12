#!/bin/bash
# ── msolutions ops script — version-controlled in msolutions_custom/deploy/ ──
# Live copy: /opt/scripts/predeploy_backup.sh (called by .github/workflows/deploy.yml).
#
# Mandatory pre-deployment backup. EXIT CODE != 0 MEANS: DO NOT DEPLOY.
#   predeploy_backup.sh <git_sha> <deployment_ref>
# For the control DB + every active customer:
#   1. pg_dump (plain SQL, the format backup_restore.sh / the module load) + filestore tar
#   2. sha256 of both, dump completeness marker checked
#   3. restore test: each dump is loaded into a throw-away database vfy_pre_<tenant>
#      with ON_ERROR_STOP and its table count compared to the source, then dropped
#   4. restic upload to B2 (tags preupdate, sha-<sha>); the snapshot id and stored file count are checked
#   5. one record per tenant in .backup_status/manual (source pre_update) so the
#      msolutions_saas Backups tab shows "Automatic backup before Update"
# Local copies: /opt/backups/preupdate/<ts>/, newest KEEP kept.
set -euo pipefail

SHA="${1:-unknown}"; RUN="${2:-manual}"
[ -r /opt/scripts/backup.env ] && . /opt/scripts/backup.env
: "${FILESTORE:?}"; : "${RESTIC_REPOSITORY:?}"; : "${RESTIC_PASSWORD:?}"; : "${DB_HOST:?}"; : "${DB_PORT:?}"; : "${DB_USER:?}"
CONTROL_DB="${CONTROL_DB:-msolutions}"
KEEP="${PREUPDATE_KEEP:-5}"
ROOT=/opt/backups/preupdate
TS="$(date -u +%Y%m%dT%H%M%SZ)"
DIR="$ROOT/$TS"
FS_ROOT="$(dirname "$FILESTORE")"
REC="$FS_ROOT/.backup_status/manual"
LOCK="$FS_ROOT/.backup_locks/global.lock"
STATUS_GID="$(stat -c %g "$FILESTORE" 2>/dev/null || echo 101)"
export PGPASSWORD="${PGPASSWORD:-}"
CONN="host=$DB_HOST port=$DB_PORT user=$DB_USER sslmode=require"
# A role that may CREATE DATABASE, for the restore test (odoo_provision, from the worker config).
PROV_PW="$(sed -n 's/^db_password *= *//p' /opt/odoo/config/odoo-worker.conf)"
PROV_USER="$(sed -n 's/^db_user *= *//p' /opt/odoo/config/odoo-worker.conf)"
PCONN="host=$DB_HOST port=5432 user=$PROV_USER sslmode=require"
pq(){ PGPASSWORD="$PROV_PW" psql "$@"; }

log(){ echo "$(date -u +%FT%TZ) predeploy: $*"; }
die(){ log "FAILED: $*"; echo "$(date -u +%FT%TZ) $*" > "$ROOT/LAST_FAILED"; exit 1; }
trap 'die "unexpected error at line $LINENO"' ERR
restic_run(){ ( export RESTIC_REPOSITORY="$RESTIC_REPOSITORY" RESTIC_PASSWORD="$RESTIC_PASSWORD" \
                AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID:-}" AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY:-}"; restic "$@" ); }

mkdir -p "$DIR"
install -d -m 0750 -o root -g "$STATUS_GID" "$REC"
exec 9>"$LOCK"; flock -w 1800 9 || die "backup lock busy for 30 min"

TENANTS="$CONTROL_DB $(psql "$CONN dbname=$CONTROL_DB" -tAc "SELECT name FROM saas_tenant WHERE state='active' AND is_active_customer IS TRUE ORDER BY name")" \
  || die "cannot list active customers"
log "sha=$SHA run=$RUN tenants: $TENANTS"

declare -A DBB FSB CDB CFS
for T in $TENANTS; do
  base="${T}_$TS"
  pg_dump "$CONN dbname=$T" -Fp --no-owner --no-privileges -f "$DIR/$base.sql" || die "pg_dump $T"
  tail -c 2000 "$DIR/$base.sql" | grep -q "PostgreSQL database dump complete" || die "dump of $T is incomplete"
  if [ -d "$FILESTORE/$T" ]; then tar czf "$DIR/$base.filestore.tar.gz" -C "$FILESTORE" "$T" || die "filestore tar $T"
  else tar czf "$DIR/$base.filestore.tar.gz" --files-from /dev/null; fi
  CDB[$T]="$(sha256sum "$DIR/$base.sql" | cut -d' ' -f1)"; CFS[$T]="$(sha256sum "$DIR/$base.filestore.tar.gz" | cut -d' ' -f1)"
  DBB[$T]="$(stat -c%s "$DIR/$base.sql")"; FSB[$T]="$(stat -c%s "$DIR/$base.filestore.tar.gz")"
  gzip -t "$DIR/$base.filestore.tar.gz" || die "filestore archive of $T is corrupt"

  # restore test into a throw-away database (never a tenant name)
  V="vfy_pre_${T}"
  pq "$PCONN dbname=postgres" -qtAc "DROP DATABASE IF EXISTS \"$V\" WITH (FORCE)" >/dev/null || die "cannot reach the DB as $PROV_USER"
  pq "$PCONN dbname=postgres" -qtAc "CREATE DATABASE \"$V\" TEMPLATE template0" >/dev/null || die "cannot create $V"
  if ! pq "$PCONN dbname=$V" -q -v ON_ERROR_STOP=1 --no-psqlrc -f "$DIR/$base.sql" >/dev/null 2>"$DIR/$base.restore.err"; then
    pq "$PCONN dbname=postgres" -qtAc "DROP DATABASE IF EXISTS \"$V\" WITH (FORCE)" >/dev/null || true
    die "restore test of $T failed: $(grep -m1 ERROR "$DIR/$base.restore.err" | cut -c1-200)"
  fi
  SRC_T="$(psql "$CONN dbname=$T" -tAc "select count(*) from information_schema.tables where table_schema='public'")"
  RES_T="$(pq "$PCONN dbname=$V" -tAc "select count(*) from information_schema.tables where table_schema='public'")"
  pq "$PCONN dbname=postgres" -qtAc "DROP DATABASE IF EXISTS \"$V\" WITH (FORCE)" >/dev/null || true
  rm -f "$DIR/$base.restore.err"
  [ "$SRC_T" = "$RES_T" ] || die "restore test of $T: $RES_T tables restored, $SRC_T in production"
  log "$T ok: db $(numfmt --to=iec "${DBB[$T]}") fs $(numfmt --to=iec "${FSB[$T]}"), restore test $RES_T tables"
done
( cd "$DIR" && sha256sum ./*.sql ./*.tar.gz > SHA256SUMS )

# restic prints the snapshot id only after the snapshot is saved in B2, and its
# summary counts the files it stored. Checking both replaces a `restic ls`,
# which re-read the repository from B2 (Class B transactions, capped per day).
NF="$(find "$DIR" -type f | wc -l)"
OUT="$DIR.restic.json"; ERR="$DIR.restic.err"
SNAP=""; N=0
for attempt in 1 2 3; do   # a nightly/manual upload may hold the repository lock for a while
  restic_run backup "$DIR" --tag preupdate --tag "sha-${SHA:0:12}" --json >"$OUT" 2>"$ERR" || true
  read -r SNAP N < <(python3 - "$OUT" <<'PY'
import json, sys
snap, n = "", 0
for line in open(sys.argv[1]):
    try: m = json.loads(line)
    except ValueError: continue
    if m.get("message_type") == "summary":
        snap, n = m.get("snapshot_id") or "", m.get("total_files_processed") or 0
print(snap or "-", n)
PY
) || true
  [ "$SNAP" = "-" ] && SNAP=""
  [ -n "$SNAP" ] && break
  log "restic attempt $attempt failed: $(tail -c 300 "$ERR" | tr '\n' ' ')"; sleep 60
done
[ -n "$SNAP" ] || die "restic upload failed: $(tail -c 300 "$ERR" | tr '\n' ' ')"
[ "${N:-0}" = "$NF" ] || die "snapshot ${SNAP:0:8} stored $N files, the backup has $NF"
rm -f "$OUT" "$ERR"
log "uploaded to B2: snapshot ${SNAP:0:8} ($N files)"

for T in $TENANTS; do
  python3 - "$REC/preupdate-${T}_$TS.json" <<EOF
import json, sys
rec = {"id": "preupdate-${T}_$TS", "tenant": "$T", "date": "$(date -u -d "${TS:0:8} ${TS:9:2}:${TS:11:2}:${TS:13:2}" +%Y-%m-%dT%H:%M:%SZ)",
       "source": "pre_update", "backup_type": "pre_update", "branch": "main", "odoo_version": "19.0",
       "git_sha": "$SHA", "deployment_ref": "$RUN", "comment": "Automatic backup before Update",
       "db_bytes": ${DBB[$T]}, "fs_bytes": ${FSB[$T]}, "has_filestore": True, "local_available": True,
       "checksum_db": "${CDB[$T]}", "checksum_fs": "${CFS[$T]}",
       "reached_b2": True, "restic_snapshot_id": "${SNAP:0:8}", "restic_repo": "daily"}
with open(sys.argv[1], "w") as fh: json.dump(rec, fh)
EOF
  chgrp "$STATUS_GID" "$REC/preupdate-${T}_$TS.json"; chmod 0640 "$REC/preupdate-${T}_$TS.json"
done

ls -1d "$ROOT"/2* | sort | head -n -"$KEEP" | xargs -r rm -rf
echo "$TS $SHA" > "$ROOT/LAST_OK"; rm -f "$ROOT/LAST_FAILED"
/opt/scripts/backup_manifest.sh >/dev/null 2>&1 || true
log "done: $DIR"
