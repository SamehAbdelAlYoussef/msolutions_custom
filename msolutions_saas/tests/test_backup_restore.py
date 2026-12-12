import json
import os
import shutil
import tempfile
from datetime import datetime, timedelta
from unittest.mock import patch

import odoo
from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.msolutions_saas.models import saas_backup_restore as restore_mod


@tagged("post_install", "-at_install")
class TestBackupRestore(TransactionCase):
    """Odoo.sh-style backups: manifest fields, restore safety, permissions,
    tenant activity metrics."""

    def setUp(self):
        super().setUp()
        self.Tenant = self.env["saas.tenant"]
        self.Backup = self.env["saas.backup"]
        self.Op = self.env["saas.backup.restore"]
        self.Metric = self.env["saas.tenant.metric"]
        for target, name, repl in (
                (type(self.Tenant), "_assert_control_plane", lambda self: None),
                (type(self.Tenant), "_apply_hide_apps", lambda self: None),
                (type(self.Tenant), "_sync_user_count", lambda self: None),
                (type(self.Tenant), "_database_exists_named", lambda self, n: False),
                (self.env.cr, "commit", lambda: None)):
            p = patch.object(target, name, repl)
            p.start()
            self.addCleanup(p.stop)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        tmp = self.tmp
        p = patch.object(type(self.Op), "_data_dir", lambda self: tmp)
        p.start()
        self.addCleanup(p.stop)
        dev = self.env.ref("msolutions_saas.group_saas_developer")
        self.plain = self.env["res.users"].create({"name": "Plain", "login": "plain_bk@test.com"})
        self.dev = self.env["res.users"].create({"name": "Dev", "login": "dev_bk@test.com"})
        self.dev.write({"group_ids": [(4, dev.id)]})
        self.tenant = self.Tenant.create({"name": "acmebk", "state": "active"})

    def _sync(self, entries):
        manifest = {"generated_at": "2026-12-12T00:00:00Z", "backups": entries}
        with patch.object(type(self.Backup), "_read_manifest", lambda self: manifest):
            self.Backup._sync_backups()

    def _backup(self, **kw):
        e = {"id": "nightly-acmebk-2026-12-11", "tenant": "acmebk",
             "date": "2026-12-11T02:30:00Z", "source": "nightly", "db_bytes": 5000,
             "fs_bytes": 100, "has_filestore": True, "reached_b2": True}
        e.update(kw)
        self._sync([e])
        return self.Backup.search([("ref_key", "=", e["id"])])

    # ---- manifest ------------------------------------------------------
    def test_manifest_new_keys_are_read(self):
        b = self._backup(id="preupd-acmebk-1", source="pre_update", git_sha="38fc890b1234",
                         odoo_version="19.0", branch="main", deployment_ref="run-42",
                         checksum_db="abc", checksum_fs="def", local_available=False)
        self.assertEqual(b.backup_type, "pre_update")
        self.assertEqual(b.git_sha_short, "38fc890b")
        self.assertEqual((b.deployment_ref, b.checksum_db, b.checksum_fs), ("run-42", "abc", "def"))
        self.assertFalse(b.local_available)
        self.assertEqual(b.verify_state, "unverified")

    def test_manifest_old_entries_keep_working(self):
        b = self._backup()
        self.assertEqual(b.backup_type, "daily")
        self.assertTrue(b.local_available)
        self.assertEqual(b.branch, "main")
        self.assertTrue(b.odoo_version)
        manual = self._backup(id="manual-acmebk-1", source="manual")
        self.assertEqual(manual.backup_type, "manual")
        self.assertFalse(manual.local_available)          # B2 only -> no direct download
        weird = self._backup(id="x-1", source="something_new")
        self.assertEqual(weird.source, "nightly")          # unknown source never breaks the sync

    def test_sync_does_not_reset_verification(self):
        b = self._backup()
        b.write({"verify_state": "verified"})
        self._backup()
        self.assertEqual(b.verify_state, "verified")

    # ---- restore safety --------------------------------------------------
    def test_restore_wizard_defaults_to_a_new_database(self):
        b = self._backup()
        wiz = self.env["saas.backup.restore.wizard"].with_user(self.dev).with_context(
            default_backup_id=b.id).create({})
        self.assertEqual(wiz.mode, "new")
        self.assertTrue(wiz.target_db.startswith("acmebk_restore_"))
        self.assertTrue(wiz.include_filestore)
        with self.assertRaises(UserError):                 # no typed confirmation
            wiz.action_confirm()
        wiz.confirm_text = "RESTORE"
        wiz.action_confirm()
        op = self.Op.search([("backup_id", "=", b.id)])
        self.assertEqual(op.kind, "restore_new")
        self.assertNotEqual(op.target_db, "acmebk")

    def test_restore_never_targets_an_existing_database(self):
        b = self._backup()
        with self.assertRaises(UserError):
            self.Op._queue(b, "restore_new", target_db="acmebk")  # the tenant itself
        with self.assertRaises(UserError):
            self.Op._queue(b, "restore_new", target_db="Bad Name")

    def test_production_overwrite_needs_typed_name_and_reason(self):
        b = self._backup()
        Wiz = self.env["saas.backup.restore.wizard"].with_user(self.dev)
        wiz = Wiz.create({"backup_id": b.id, "mode": "prod", "prod_confirm_name": "wrong",
                          "reason": "customer asked"})
        with self.assertRaises(UserError):
            wiz.action_confirm()
        wiz.write({"prod_confirm_name": "acmebk", "reason": False})
        with self.assertRaises(UserError):
            wiz.action_confirm()
        wiz.write({"reason": "customer deleted invoices"})
        wiz.action_confirm()
        op = self.Op.search([("kind", "=", "restore_prod")])
        self.assertEqual(op.state, "awaiting_host")        # never 'done' until the host says so
        req = os.path.join(self.tmp, restore_mod.PROD_SPOOL_REL, "%d.json" % op.id)
        payload = json.load(open(req))
        self.assertEqual(payload["tenant"], "acmebk")
        self.assertIn("backup_current", payload["steps"])
        # host reports success -> only then done
        res_dir = os.path.join(self.tmp, restore_mod.PROD_RESULT_REL)
        os.makedirs(res_dir)
        json.dump({"id": op.id, "status": "ok", "message": "restored"},
                  open(os.path.join(res_dir, "%d.json" % op.id), "w"))
        self.Op._collect_prod_results()
        self.assertEqual(op.state, "done")

    def test_unauthorized_user_cannot_restore_or_download(self):
        b = self._backup()
        with self.assertRaises(AccessError):
            self.env["saas.backup.restore.wizard"].with_user(self.plain).create(
                {"backup_id": b.id, "confirm_text": "RESTORE"}).action_confirm()
        with self.assertRaises(UserError):
            b.with_user(self.plain).action_download()
        with self.assertRaises(UserError):
            b.with_user(self.plain).action_verify()
        with self.assertRaises(AccessError):
            self.Op.with_user(self.plain).search([])

    def test_staging_failure_fails_the_operation_and_marks_backup(self):
        b = self._backup()
        op = self.Op._queue(b, "verify")
        self.assertEqual(b.verify_state, "verifying")
        op._request_staging()
        self.assertTrue(os.path.exists(os.path.join(self.tmp, restore_mod.RESTORE_SPOOL_REL,
                                                    "r%d.json" % op.id)))
        res_dir = os.path.join(self.tmp, restore_mod.RESTORE_RESULT_REL)
        os.makedirs(res_dir)
        json.dump({"id": op.id, "status": "failed", "message": "not found"},
                  open(os.path.join(res_dir, "r%d.json" % op.id), "w"))
        self.Op._collect_staged()
        self.assertEqual(op.state, "failed")
        self.assertEqual(b.verify_state, "failed")

    def _verify_with_host_result(self, result):
        b = self._backup()
        op = self.Op._queue(b, "verify")
        op._request_staging()
        with open(os.path.join(self.tmp, restore_mod.RESTORE_SPOOL_REL, "r%d.json" % op.id)) as fh:
            self.assertIs(json.load(fh)["verify"], True)
        res_dir = os.path.join(self.tmp, restore_mod.RESTORE_RESULT_REL)
        os.makedirs(res_dir, exist_ok=True)
        with open(os.path.join(res_dir, "r%d.json" % op.id), "w") as fh:
            json.dump(dict({"id": op.id, "status": "ok", "message": "fetched"}, **result), fh)
        with patch.object(type(self.Op), "_run_load") as load:
            self.Op._collect_staged()
            self.assertFalse(self.Op._claim())
            load.assert_not_called()
        return b, op

    def test_verify_records_the_isolated_check_and_never_loads_the_db_server(self):
        b, op = self._verify_with_host_result({"verified": {
            "ok": True, "message": "Restored in an isolated container", "tables": 528,
            "modules": 99, "users": 1, "attachments": 462, "files": 463}})
        self.assertEqual(op.state, "done")
        self.assertEqual((op.table_count, op.attachment_count, op.fs_file_count), (528, 462, 463))
        self.assertEqual(b.verify_state, "verified")

    def test_failed_isolated_check_fails_the_verification(self):
        b, op = self._verify_with_host_result({"verified": {
            "ok": False, "message": "1 of 462 attachments are missing", "tables": 528}})
        self.assertEqual(op.state, "failed")
        self.assertEqual(b.verify_state, "failed")
        self.assertIn("missing", op.message)

    def test_host_without_isolated_check_fails_instead_of_loading(self):
        b, op = self._verify_with_host_result({})
        self.assertEqual(op.state, "failed")
        self.assertEqual(b.verify_state, "failed")

    def test_invalid_import_file_is_refused(self):
        with self.assertRaises(UserError):
            self.Op._queue_import(self.tenant, "x.exe", b"data", "acmebk_import_1")
        self.env["ir.config_parameter"].sudo().set_param("msolutions_saas.import_max_mb", "0")
        with self.assertRaises(UserError):
            self.Op._queue_import(self.tenant, "x.zip", b"data", "acmebk_import_2")

    def test_corrupt_zip_is_detected(self):
        self.env["ir.config_parameter"].sudo().set_param("msolutions_saas.import_max_mb", "10")
        op = self.Op._queue_import(self.tenant, "x.zip", b"not a zip at all", "acmebk_import_3")
        with self.assertRaises(Exception):
            op._source_files()

    def test_filestore_mismatch_fails_verification(self):
        op = self.Op.create({"kind": "verify", "tenant_name": "acmebk", "target_db": "vfy_x"})

        class Cr:
            def __init__(self):
                self.answers = [[(120,)], [(10,)], [(3,)], [(5,)], [("ab/abcd",)]]

            def execute(self, *a):
                self.cur = self.answers.pop(0)

            def fetchone(self):
                return self.cur[0]

            def fetchall(self):
                return self.cur

            def close(self):
                pass

        class Conn:
            def cursor(self):
                return Cr()

        with patch("odoo.sql_db.db_connect", lambda name: Conn()), \
                patch.object(odoo.tools.config, "filestore", lambda name: os.path.join(self.tmp, "nofs")):
            ok, msg = op._verify()
        self.assertFalse(ok)
        self.assertIn("filestore mismatch", msg)
        self.assertFalse(op.smoke_ok)

    # ---- metrics ---------------------------------------------------------
    def test_traffic_json_upserts_by_tenant_and_bucket(self):
        data = {"buckets": [
            {"host": "acmebk.msolutions-eg.com", "ts": "2026-12-12T10:07:00Z",
             "requests": 12, "errors_5xx": 1, "avg_ms": 120, "p95_ms": 400},
            {"host": "unknown.msolutions-eg.com", "ts": "2026-12-12T10:05:00Z", "requests": 5}]}
        self.assertEqual(self.Metric._collect_traffic(self.tenant, data), 1)
        m = self.Metric.search([("tenant_id", "=", self.tenant.id)])
        self.assertEqual(len(m), 1)
        self.assertEqual(m.ts, datetime(2026, 12, 12, 10, 5))     # 5-minute bucket
        self.assertEqual((m.requests, m.hour_of_day, m.weekday), (12, 10, "5"))
        data["buckets"][0]["requests"] = 20                         # same bucket -> update
        self.Metric._collect_traffic(self.tenant, data)
        self.assertEqual(len(self.Metric.search([("tenant_id", "=", self.tenant.id)])), 1)
        self.assertEqual(m.requests, 20)

    def test_db_sample_computes_transactions_per_minute(self):
        t0 = datetime(2026, 12, 12, 10, 0)
        rows = {"acmebk": (3, 1, 1000, 50 * 1048576)}
        with patch.object(type(self.Metric), "_sample_db", lambda self: rows):
            self.Metric._collect_db(self.tenant, t0)
            rows["acmebk"] = (4, 2, 1600, 50 * 1048576)
            self.Metric._collect_db(self.tenant, t0 + timedelta(minutes=5))
        last = self.Metric.search([("tenant_id", "=", self.tenant.id)], limit=1)
        self.assertEqual(last.xact_per_min, 120.0)
        self.assertEqual((last.connections, last.active_queries, last.db_size_mb), (4, 2, 50.0))

    def test_retention_removes_old_samples(self):
        old = self.Metric.create({"tenant_id": self.tenant.id,
                                  "ts": fields.Datetime.now() - timedelta(days=91)})
        new = self.Metric.create({"tenant_id": self.tenant.id,
                                  "ts": fields.Datetime.now() - timedelta(days=1)})
        self.Metric._cleanup()
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_untrusted_import_with_psql_commands_or_cluster_sql_is_refused(self):
        op = self.env["saas.backup.restore"].new({"kind": "import"})
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        good = os.path.join(tmp, "good.sql")
        with open(good, "w") as fh:
            fh.write("\\restrict abc\nCREATE TABLE t (a text);\nCOPY public.t (a) FROM stdin;\n"
                     "\\\\leading backslash in data\n\\.\nCREATE EXTENSION IF NOT EXISTS unaccent;\n"
                     "ALTER TABLE t OWNER TO x;\n\\unrestrict abc\n")
        op._assert_safe_import(good, "sql")  # plain pg_dump output passes
        for bad in ("\\connect sameh\nDROP TABLE res_users;\n", "\\! rm -rf /\n",
                    "DROP DATABASE sameh;\n", "ALTER ROLE odoo_web SUPERUSER;\n",
                    "COPY t FROM PROGRAM 'id';\n"):
            path = os.path.join(tmp, "bad.sql")
            with open(path, "w") as fh:
                fh.write("CREATE TABLE t (a text);\n" + bad)
            with self.assertRaises(UserError, msg=bad):
                op._assert_safe_import(path, "sql")

    def test_restored_copies_load_into_a_quarantined_work_database(self):
        Op = self.env["saas.backup.restore"]
        self.assertEqual(Op.new({"target_db": "vfy_sameh_1"})._work_db(), "vfy_sameh_1")
        self.assertEqual(Op.new({"target_db": "sameh_restore_20261212_0100"})._work_db(),
                         "rst_sameh_restore_20261212_0100")
        self.assertNotIn("rst_x", odoo.service.db.list_dbs(True))
