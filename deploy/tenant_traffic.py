#!/usr/bin/env python3
"""Per-tenant web traffic in 5-minute buckets, for the msolutions_saas Activity chart.

Reads the nginx access log (log_format "saas": ... host=$host rt=$request_time
urt=$upstream_response_time) and writes
<filestore>/.tenant_status/tenant_traffic.json:

  {"generated_at": "2026-12-12T10:07:00Z",
   "buckets": [{"host": "sameh.msolutions-eg.com", "ts": "2026-12-12T10:05:00Z",
                "requests": 12, "errors_5xx": 0, "avg_ms": 120, "p95_ms": 400}]}

Only the last WINDOW_H hours are written; the module upserts by (tenant, ts), so
re-sending a bucket is harmless. Static assets and bot hits (444) are skipped.
Run by odoo-tenant-traffic.timer every 5 minutes. Read-only on the log.
"""
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

LOG = os.environ.get("ACCESS_LOG", "/opt/odoo/logs/nginx/access.log")
OUT = os.environ.get("TRAFFIC_JSON", "/opt/odoo/filestore/.tenant_status/tenant_traffic.json")
DOMAIN = os.environ.get("BASE_DOMAIN", "msolutions-eg.com")
WINDOW_H = int(os.environ.get("WINDOW_H", "3"))
TAIL_BYTES = 64 * 1024 * 1024

LINE = re.compile(r'\[(?P<t>[^\]]+)\] "(?P<m>\S+) (?P<u>\S+)[^"]*" (?P<s>\d{3}) .* host=(?P<h>\S+) rt=(?P<rt>[\d.]+)')
SKIP = re.compile(r"^/(web/static/|websocket|longpolling/|web/assets/|web/image|favicon)")


def lines(path):
    """The log's tail (and the rotated file's tail just after a rotation)."""
    for p in (path + ".1", path):
        try:
            with open(p, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                fh.seek(max(0, fh.tell() - TAIL_BYTES))
                for raw in fh:
                    yield raw.decode("utf-8", "replace")
        except FileNotFoundError:
            continue


def main():
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=WINDOW_H)
    buckets = defaultdict(list)
    errors = defaultdict(int)
    suffix = "." + DOMAIN
    for line in lines(LOG):
        m = LINE.search(line)
        if not m or m["s"] == "444" or SKIP.match(m["u"]):
            continue
        host = m["h"].lower()
        if not host.endswith(suffix):
            continue
        try:
            ts = datetime.strptime(m["t"], "%d/%b/%Y:%H:%M:%S %z").astimezone(timezone.utc)
        except ValueError:
            continue
        if ts < since:
            continue
        b = ts.replace(minute=ts.minute - ts.minute % 5, second=0, microsecond=0)
        key = (host, b)
        buckets[key].append(float(m["rt"]) * 1000)
        if m["s"].startswith("5"):
            errors[key] += 1
    out = []
    for (host, b), times in sorted(buckets.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        times.sort()
        out.append({
            "host": host, "ts": b.strftime("%Y-%m-%dT%H:%M:%SZ"), "requests": len(times),
            "errors_5xx": errors[(host, b)], "avg_ms": round(sum(times) / len(times)),
            "p95_ms": round(times[min(len(times) - 1, int(len(times) * 0.95))]),
        })
    tmp = OUT + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({"generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "buckets": out}, fh)
    os.chmod(tmp, 0o640)
    os.chown(tmp, -1, os.stat(os.path.dirname(OUT)).st_gid)  # readable by the Odoo container's group
    os.replace(tmp, OUT)
    print(f"{len(out)} bucket(s) written to {OUT}")


if __name__ == "__main__":
    sys.exit(main())
