#!/bin/bash
# ── msolutions ops script — version-controlled in msolutions_custom/deploy/ ──
# Live copy: /opt/scripts/isolated_restore_check.sh
#
# Proves a backup restores WITHOUT touching the production database server:
# the dump is loaded into a throw-away PostgreSQL container on this host that
# has no network, capped resources, and is removed afterwards with its data.
#
#   isolated_restore_check.sh <label> <dump.sql> <filestore.tar.gz | filestore dir | ->
#
# Checks: dump completeness marker, load with ON_ERROR_STOP (any SQL error
# fails), the database is not empty, and EVERY attachment the database
# references exists in the filestore. The last stdout line is a JSON object:
#   {"label","ok","message","tables","modules","users","partners",
#    "attachments","missing","files","seconds"}
# Exit code 0 only when ok. Used by predeploy_backup.sh and backup_restore.sh.
set -uo pipefail

LABEL="${1:?label}"; SQL="${2:?dump.sql}"; FS="${3:--}"
IMAGE="${ISOLATED_PG_IMAGE:-postgres:16.14}"
C="isolated_restore_$$_$RANDOM"
T0=$(date +%s)
W="$(mktemp -d /tmp/isolated_restore.XXXXXX)"
TABLES=0 MODULES=0 USERS=0 PARTNERS=0 NEED=0 MISSING=0 FILES=0

report(){   # report <ok:true|false> <message>
  LABEL="$LABEL" OK="$1" MSG="$2" TABLES=$TABLES MODULES=$MODULES USERS=$USERS PARTNERS=$PARTNERS \
  NEED=$NEED MISSING=$MISSING FILES=$FILES SECS=$(( $(date +%s) - T0 )) python3 -c '
import json, os
e = os.environ
print(json.dumps({"label": e["LABEL"], "ok": e["OK"] == "true", "message": e["MSG"],
  "tables": int(e["TABLES"]), "modules": int(e["MODULES"]), "users": int(e["USERS"]),
  "partners": int(e["PARTNERS"]), "attachments": int(e["NEED"]), "missing": int(e["MISSING"]),
  "files": int(e["FILES"]), "seconds": int(e["SECS"])}))'
}
fail(){ report false "$*"; exit 1; }
cleanup(){ docker rm -f "$C" >/dev/null 2>&1; rm -rf "$W"; }
trap cleanup EXIT

# One isolated restore at a time on this host, so tests never pile up.
exec 8>/run/lock/isolated_restore.lock
flock -w 3600 8 || fail "another isolated restore is still running"

[ -f "$SQL" ] || fail "dump not found"
tail -c 2000 "$SQL" | grep -q "PostgreSQL database dump complete" || fail "dump is incomplete (no completeness marker)"

docker image inspect "$IMAGE" >/dev/null 2>&1 || docker pull -q "$IMAGE" >/dev/null 2>&1 \
  || fail "PostgreSQL image $IMAGE unavailable"
# No network, 1 CPU at low priority, 2 GB RAM, no swap. Durability settings
# are off because this data is thrown away.
docker run -d --name "$C" --network none --cpus 1 --cpu-shares 256 \
  --memory 2g --memory-swap 2g --pids-limit 512 -e POSTGRES_HOST_AUTH_METHOD=trust \
  "$IMAGE" -c fsync=off -c synchronous_commit=off -c full_page_writes=off >/dev/null \
  || fail "could not start the isolated PostgreSQL container"
for _ in $(seq 60); do docker exec "$C" pg_isready -U postgres -q 2>/dev/null && break; sleep 1; done
docker exec "$C" pg_isready -U postgres -q || fail "isolated PostgreSQL did not start"
# Roles the dumps may name (ownership); harmless if unused.
docker exec "$C" psql -U postgres -qXc "CREATE ROLE odoo_web; CREATE ROLE odoo_provision; CREATE ROLE odoo;" >/dev/null 2>&1
docker exec "$C" createdb -U postgres verify || fail "could not create the test database"

if ! timeout 1800 docker exec -i "$C" psql -U postgres -d verify -X -q -v ON_ERROR_STOP=1 \
       < "$SQL" > "$W/load.log" 2>&1; then
  fail "restore failed: $(grep -m1 -E 'ERROR|FATAL' "$W/load.log" | cut -c1-200)"
fi

q(){ docker exec "$C" psql -U postgres -d verify -XAtc "$1"; }
TABLES=$(q "select count(*) from information_schema.tables where table_schema='public'") || fail "cannot query the restored database"
MODULES=$(q "select count(*) from ir_module_module where state='installed'" 2>/dev/null || echo 0)
USERS=$(q "select count(*) from res_users where active" 2>/dev/null || echo 0)
PARTNERS=$(q "select count(*) from res_partner" 2>/dev/null || echo 0)
q "select distinct store_fname from ir_attachment where coalesce(store_fname,'') <> ''" 2>/dev/null \
  | sort -u > "$W/need" || : > "$W/need"
NEED=$(wc -l < "$W/need")

# Every file the filestore holds, as "<2 hex>/<sha1>" relative names.
if [ "$FS" = "-" ]; then : > "$W/have"
elif [ -d "$FS" ]; then
  ( cd "$FS" && find . -type f | sed 's#^\./##' ) > "$W/have.raw"
elif [ -f "$FS" ]; then
  nice -n 19 tar -tzf "$FS" > "$W/have.raw" 2> "$W/tar.err" || fail "filestore archive is corrupt: $(head -c 200 "$W/tar.err")"
  grep -v '/$' "$W/have.raw" > "$W/have.tmp" || true; mv "$W/have.tmp" "$W/have.raw"
else fail "filestore not found"; fi
[ -f "$W/have.raw" ] && grep -oE '[0-9a-f]{2}/[0-9a-f]{40}$' "$W/have.raw" | sort -u > "$W/have"
FILES=$(wc -l < "$W/have")
MISSING=$(comm -23 "$W/need" "$W/have" | wc -l)

[ "$TABLES" -ge 50 ] && [ "$MODULES" -ge 1 ] && [ "$USERS" -ge 1 ] \
  || fail "restored database looks empty (tables $TABLES, modules $MODULES, users $USERS)"
[ "$MISSING" = 0 ] || fail "$MISSING of $NEED attachments are missing from the filestore"
report true "Restored in an isolated container and verified: $TABLES tables, $MODULES modules, $USERS users, $NEED attachments all present."
