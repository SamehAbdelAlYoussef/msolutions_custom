#!/bin/bash
# Weekly proof that the offsite copy restores: pull the newest nightly dump of
# one tenant back from B2, check it is a complete pg_dump and byte-identical to
# the local copy, then delete it. Live copy: /opt/scripts/b2_restore_test.sh,
# run by odoo-b2-restore-test.timer. Result in /opt/backups/B2_RESTORE_TEST.log;
# on failure also /opt/backups/B2_RESTORE_TEST_FAILED and the alert webhook.
# Cost: a few Class B reads (the restic cache holds the index).
set -uo pipefail
[ -r /opt/scripts/backup.env ] && . /opt/scripts/backup.env
TENANT="${1:-sameh}"
LOCAL_DIR="${LOCAL_DIR:-/opt/backups/local}"; ROOT="$(dirname "$LOCAL_DIR")"
LOG="$ROOT/B2_RESTORE_TEST.log"
TMP="$(mktemp -d /tmp/b2test.XXXXXX)"; trap 'rm -rf "$TMP"' EXIT

fail(){
  echo "$(date -u +%FT%TZ) FAILED $TENANT: $*" | tee -a "$LOG" > "$ROOT/B2_RESTORE_TEST_FAILED"
  [ -n "${ALERT_WEBHOOK:-}" ] && curl -fsS -m10 -X POST "$ALERT_WEBHOOK" -H 'Content-Type: application/json' \
    -d "{\"text\":\"Odoo B2 restore test FAILED ($TENANT)\"}" >/dev/null 2>&1
  exit 1
}

DATE="$(ls "$LOCAL_DIR" | sort | tail -1)"
SRC="$LOCAL_DIR/$DATE/$TENANT.sql"
[ -f "$SRC" ] || fail "no local dump $SRC"
( export RESTIC_REPOSITORY RESTIC_PASSWORD AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
  timeout 1800 restic restore latest --tag "odoo-$DATE" --target "$TMP" --include "$SRC" ) \
  > "$TMP/restic.log" 2>&1 || fail "restic restore: $(tail -c 300 "$TMP/restic.log" | tr '\n' ' ')"
GOT="$TMP$SRC"
[ -f "$GOT" ] || fail "snapshot odoo-$DATE has no $TENANT.sql"
tail -c 200 "$GOT" | grep -q "PostgreSQL database dump complete" || fail "restored dump is incomplete"
[ "$(sha256sum < "$GOT")" = "$(sha256sum < "$SRC")" ] || fail "restored dump differs from the local copy"
rm -f "$ROOT/B2_RESTORE_TEST_FAILED"
echo "$(date -u +%FT%TZ) OK $TENANT odoo-$DATE $(stat -c %s "$GOT") bytes restored from B2, identical to local" | tee -a "$LOG"
