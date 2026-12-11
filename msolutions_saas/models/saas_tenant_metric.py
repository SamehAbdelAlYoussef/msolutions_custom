import json
import logging
import os
from contextlib import closing
from datetime import datetime, timedelta

import odoo
from odoo import api, fields, models

_logger = logging.getLogger(__name__)

# Written by the host (nginx access-log aggregator), read-only for the container.
TRAFFIC_REL_PATH = os.path.join(".tenant_status", "tenant_traffic.json")
BUCKET_MIN = 5
RETENTION_DAYS = 90
WEEKDAYS = [("0", "Monday"), ("1", "Tuesday"), ("2", "Wednesday"), ("3", "Thursday"),
            ("4", "Friday"), ("5", "Saturday"), ("6", "Sunday")]


def _bucket(dt):
    return dt.replace(minute=dt.minute - dt.minute % BUCKET_MIN, second=0, microsecond=0)


def _parse_ts(value):
    if not value:
        return None
    try:
        return datetime.strptime(value.replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


class SaasTenantMetric(models.Model):
    """One 5-minute sample of a tenant's load: database (sampled by the module)
    and web traffic (aggregated by the host from nginx). Peak hours come from
    the pivot hour_of_day x weekday."""
    _name = "saas.tenant.metric"
    _description = "SaaS tenant activity sample (5 min)"
    _order = "ts desc, id desc"
    _rec_name = "ts"

    tenant_id = fields.Many2one("saas.tenant", required=True, ondelete="cascade", index=True)
    ts = fields.Datetime("Time (UTC)", required=True, index=True)
    connections = fields.Integer("DB connections", aggregator="avg")
    active_queries = fields.Integer("Active queries", aggregator="avg")
    xact_total = fields.Float("Transactions counter", aggregator=None)
    xact_per_min = fields.Float("Transactions / min", aggregator="avg")
    db_size_mb = fields.Float("DB size (MB)", aggregator="max")
    requests = fields.Integer("Requests", aggregator="sum")
    errors_5xx = fields.Integer("5xx errors", aggregator="sum")
    avg_ms = fields.Integer("Avg response (ms)", aggregator="avg")
    p95_ms = fields.Integer("p95 response (ms)", aggregator="max")
    hour_of_day = fields.Integer("Hour (UTC)", compute="_compute_calendar", store=True,
                                 aggregator=None)
    weekday = fields.Selection(WEEKDAYS, compute="_compute_calendar", store=True)

    _tenant_ts_uniq = models.Constraint("UNIQUE (tenant_id, ts)",
                                        "One sample per tenant and 5-minute bucket.")

    @api.depends("ts")
    def _compute_calendar(self):
        for rec in self:
            rec.hour_of_day = rec.ts.hour if rec.ts else 0
            rec.weekday = str(rec.ts.weekday()) if rec.ts else False

    # ------------------------------------------------------------------
    @api.model
    def _upsert(self, tenant_id, ts, vals):
        rec = self.search([("tenant_id", "=", tenant_id), ("ts", "=", ts)], limit=1)
        if rec:
            rec.write(vals)
            return rec
        return self.create(dict(vals, tenant_id=tenant_id, ts=ts))

    @api.model
    def _sample_db(self):
        """All tenant databases in ONE query on the postgres database."""
        conn = odoo.sql_db.db_connect("postgres")
        with closing(conn.cursor()) as cr:
            cr.execute("""
                SELECT d.datname,
                       COALESCE(a.conns, 0), COALESCE(a.active, 0),
                       s.xact_commit + s.xact_rollback,
                       pg_database_size(d.datname)
                  FROM pg_database d
                  JOIN pg_stat_database s ON s.datid = d.oid
             LEFT JOIN (SELECT datname, count(*) AS conns,
                               count(*) FILTER (WHERE state = 'active') AS active
                          FROM pg_stat_activity
                         WHERE backend_type = 'client backend'
                      GROUP BY datname) a ON a.datname = d.datname
                 WHERE NOT d.datistemplate""")
            return {r[0]: r[1:] for r in cr.fetchall()}

    @api.model
    def _collect_db(self, tenants, ts):
        rows = self._sample_db()
        for tenant in tenants:
            row = rows.get(tenant.name)
            if not row:
                continue
            conns, active, xact, size = row
            prev = self.search([("tenant_id", "=", tenant.id), ("ts", "<", ts),
                                ("xact_total", ">", 0)], order="ts desc", limit=1)
            per_min = 0.0
            if prev and xact >= prev.xact_total:
                minutes = max((ts - prev.ts).total_seconds() / 60.0, 1.0)
                per_min = round((xact - prev.xact_total) / minutes, 1)
            self._upsert(tenant.id, ts, {
                "connections": conns, "active_queries": active, "xact_total": float(xact),
                "xact_per_min": per_min, "db_size_mb": round(size / 1048576.0, 1)})

    @api.model
    def _traffic_path(self):
        return os.path.join(odoo.tools.config["data_dir"], TRAFFIC_REL_PATH)

    @api.model
    def _collect_traffic(self, tenants, data=None):
        """Upsert the host's per-host 5-minute buckets. Unknown hosts are ignored."""
        if data is None:
            path = self._traffic_path()
            if not os.path.exists(path):
                return 0
            try:
                with open(path) as fh:
                    data = json.load(fh)
            except Exception:  # noqa: BLE001
                _logger.exception("SaaS: cannot parse %s", path)
                return 0
        by_name = {t.name: t for t in tenants}
        n = 0
        for b in (data or {}).get("buckets", []):
            tenant = by_name.get((b.get("host") or "").split(".")[0])
            ts = _parse_ts(b.get("ts"))
            if not tenant or not ts:
                continue
            self._upsert(tenant.id, _bucket(ts), {
                "requests": int(b.get("requests") or 0),
                "errors_5xx": int(b.get("errors_5xx") or 0),
                "avg_ms": int(b.get("avg_ms") or 0),
                "p95_ms": int(b.get("p95_ms") or 0)})
            n += 1
        return n

    @api.model
    def _cleanup(self):
        cut = fields.Datetime.now() - timedelta(days=RETENTION_DAYS)
        self.search([("ts", "<", cut)]).unlink()

    @api.model
    def _cron_collect(self):
        self.env["saas.tenant"]._assert_control_plane()
        Metric = self.sudo()
        tenants = self.env["saas.tenant"].sudo().search([("state", "=", "active")])
        ts = _bucket(fields.Datetime.now())
        try:
            Metric._collect_db(tenants, ts)
        except Exception:  # noqa: BLE001 -- traffic still gets collected
            _logger.exception("SaaS: database sampling failed")
        Metric._collect_traffic(tenants)
        Metric._cleanup()
