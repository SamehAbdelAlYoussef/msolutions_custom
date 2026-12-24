from unittest.mock import patch

import odoo.http
from odoo.tests import TransactionCase, tagged

from odoo.addons import saas_dbfilter


@tagged("post_install", "-at_install")
class TestDbListCache(TransactionCase):

    def setUp(self):
        super().setUp()
        self.calls = 0
        self.dbs = ["acme", "beta"]
        self.now = 1000.0
        self.startPatcher(patch.dict(saas_dbfilter._db_list_cache, {"at": None, "dbs": []}))
        self.startPatcher(patch.dict(odoo.http.config.options, {"dbfilter": "^%d$"}))
        self.startPatcher(patch.object(saas_dbfilter._dbsvc, "list_dbs", self._list_dbs))
        self.startPatcher(patch.object(saas_dbfilter.time, "monotonic", lambda: self.now))

    def _list_dbs(self, force=False):
        self.calls += 1
        return list(self.dbs)

    def _get(self, name):
        return saas_dbfilter._cached_db_list(force=True, host=name + ".example.com")

    def test_list_is_reused_then_refreshed(self):
        self.assertEqual(self._get("acme"), ["acme"])
        self.assertEqual(self._get("beta"), ["beta"])
        self.assertEqual(self.calls, 1)
        self.now += saas_dbfilter.DB_LIST_TTL + 1
        self._get("acme")
        self.assertEqual(self.calls, 2)

    def test_host_never_gets_another_tenant(self):
        self._get("acme")
        self.assertEqual(self._get("acm"), [])
        self.assertEqual(self._get("acmebeta"), [])

    def test_new_tenant_is_found_without_waiting(self):
        self._get("acme")
        self.dbs.append("newone")
        self.now += saas_dbfilter.DB_LIST_MISS_TTL + 1
        self.assertEqual(self._get("newone"), ["newone"])

    def test_failure_is_not_kept(self):
        self.dbs = []
        self.assertEqual(self._get("acme"), [])
        self.dbs = ["acme"]
        self.assertEqual(self._get("acme"), ["acme"])


@tagged("post_install", "-at_install")
class TestQuietSync(TransactionCase):

    def test_health_sync_keeps_caches(self):
        """An unchanged fleet must not clear the caches of every worker."""
        Tenant = self.env["saas.tenant"]
        data = {"generated_at": "2026-01-01T00:00:00Z", "checked": [],
                "orphan_dbs": [], "unreachable_count": 0, "orphan_count": 0}
        cls = type(Tenant)
        with patch.object(cls, "_assert_control_plane", lambda self: None), \
                patch.object(cls, "_read_health", lambda self: data), \
                patch.object(self.env.cr, "commit", lambda: None):
            Tenant._sync_reachability()
            data["generated_at"] = "2026-01-01T00:05:00Z"
            with patch.object(type(self.env["ir.config_parameter"]), "write") as write, \
                    patch.object(type(self.env["ir.config_parameter"]), "create") as create:
                Tenant._sync_reachability()
        write.assert_not_called()
        create.assert_not_called()
