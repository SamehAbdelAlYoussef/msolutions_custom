#!/bin/bash
# ── msolutions ops script — version-controlled in msolutions_custom/deploy/ ──
# Live copy: /opt/scripts/postdeploy_check.sh (called by .github/workflows/deploy.yml).
# Post-deployment verification. Exit != 0 = the deployment is NOT confirmed.
# Checks: containers up, nginx config valid, every active tenant + the control DB
# answers /web/health and /web/login, websocket upstream answers, PgBouncer and
# Postgres accept connections, the cron worker logs cron activity, no 5xx burst.
set -uo pipefail
[ -r /opt/scripts/backup.env ] && . /opt/scripts/backup.env
DOMAIN="${BASE_DOMAIN:-msolutions-eg.com}"
CONTROL_DB="${CONTROL_DB:-msolutions}"
export PGPASSWORD="${PGPASSWORD:-}"
CONN="host=$DB_HOST port=$DB_PORT user=$DB_USER sslmode=require"
fail=0
ok(){ echo "OK   $*"; }
bad(){ echo "FAIL $*"; fail=1; }

for c in odoo_nginx odoo_web odoo_heavy odoo_gevent odoo_worker odoo_trial; do
  [ "$(docker inspect -f '{{.State.Running}}' $c 2>/dev/null)" = true ] && ok "container $c running" || bad "container $c not running"
done
docker exec odoo_nginx nginx -t >/dev/null 2>&1 && ok "nginx config valid" || bad "nginx config invalid"

psql "$CONN dbname=$CONTROL_DB" -tAc "select 1" >/dev/null 2>&1 && ok "PgBouncer + Postgres accept connections" || bad "database not reachable through PgBouncer"
TENANTS=$(psql "$CONN dbname=$CONTROL_DB" -tAc "SELECT name FROM saas_tenant WHERE state='active' AND is_active_customer IS TRUE ORDER BY name" 2>/dev/null)

# Odoo needs a few seconds per worker to load each registry after a restart.
for t in $CONTROL_DB $TENANTS; do
  host="$t.$DOMAIN"; [ "$t" = "$CONTROL_DB" ] && host="$DOMAIN"
  code=000
  for i in 1 2 3 4 5 6; do
    code=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 60 "https://$host/web/health")
    [ "$code" = 200 ] && break; sleep 10
  done
  [ "$code" = 200 ] && ok "$host /web/health 200" || bad "$host /web/health $code"
  lcode=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 60 "https://$host/web/login")
  [ "$lcode" = 200 ] && ok "$host /web/login 200" || bad "$host /web/login $lcode"
done

# Warm every interactive worker: each odoo_web worker loads a tenant's registry
# on its first request for that tenant (1-5 s). Hit the login page in parallel
# enough times that every worker caches every tenant now, instead of leaving
# the first real visitor after a restart to pay that cost.
for t in $CONTROL_DB $TENANTS; do
  host="$t.$DOMAIN"; [ "$t" = "$CONTROL_DB" ] && host="$DOMAIN"
  for i in $(seq 1 ${WARM_REQUESTS:-24}); do
    curl -sk -o /dev/null --max-time 60 "https://$host/web/login" &
  done
  wait
done
ok "workers warmed"

wcode=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 20 "https://$DOMAIN/websocket")
[ "$wcode" != 502 ] && [ "$wcode" != 000 ] && ok "websocket upstream answers ($wcode)" || bad "websocket upstream $wcode"

# cron: the worker must log cron activity within 5 minutes of the restart
for i in $(seq 1 30); do
  docker logs --since 5m odoo_worker 2>&1 | grep -q "ir_cron" && break
  grep -q "ir_cron" <(tail -n 500 /opt/odoo/logs/odoo/worker.log 2>/dev/null | awk -v t="$(date -u -d '-5 min' '+%Y-%m-%d %H:%M')" '$0 >= t') && break
  sleep 10
done
tail -n 2000 /opt/odoo/logs/odoo/worker.log | awk -v t="$(date -u -d '-6 min' '+%Y-%m-%d %H:%M')" '$0 >= t' | grep -q "ir_cron" \
  && ok "cron worker is running jobs" || bad "no cron activity in the last 6 minutes"

n5=$(tail -n 3000 /opt/odoo/logs/nginx/access.log | awk -v t="$(date -u '+%d/%b/%Y:%H')" 'index($0,t) && $9 ~ /^5/' | wc -l)
[ "$n5" -lt 20 ] && ok "5xx in the last hour: $n5" || bad "5xx burst: $n5 in the last hour"

[ $fail = 0 ] && echo "POST-DEPLOY CHECK PASSED" || echo "POST-DEPLOY CHECK FAILED"
exit $fail
