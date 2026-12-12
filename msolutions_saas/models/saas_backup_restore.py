import json
import logging
import os
import re
import shutil
import subprocess
import zipfile
from contextlib import closing
from datetime import timedelta

import odoo
from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Paths relative to the Odoo data_dir (the filestore mount shared with the host).
# Staging a backup's files reuses the host runner of "Download an existing
# backup" (deploy/backup_restore.sh): same spool, same result dir, staging under
# restore_staging/ (already allowed by that script). Our spool files are named
# r<id>.json so they never collide with download requests (<id>.json).
RESTORE_SPOOL_REL = os.path.join(".backup_spool", "restore_requests")
RESTORE_RESULT_REL = os.path.join(".backup_spool", "restore_results")
STAGING_REL = "restore_staging"
IMPORT_REL = "imports"
# Production replacement is never done by Odoo: a separate host runner takes a
# fresh backup, puts the tenant in maintenance, restores, verifies, switches.
PROD_SPOOL_REL = os.path.join(".backup_spool", "prod_restore_requests")
PROD_RESULT_REL = os.path.join(".backup_spool", "prod_restore_results")

DB_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,62}$")
STUCK_HOURS = 3


class SaasBackupRestore(models.Model):
    """One restore / verify / import operation and its result. Rows are the
    restore history: never deleted from the UI."""
    _name = "saas.backup.restore"
    _description = "SaaS backup restore / verification / import"
    _order = "requested_at desc, id desc"

    kind = fields.Selection(
        [("restore_new", "Restore into a new database"),
         ("restore_prod", "Replace production (host)"),
         ("verify", "Verify backup"),
         ("import", "Import database")],
        required=True, readonly=True)
    backup_id = fields.Many2one("saas.backup", ondelete="set null", readonly=True)
    backup_ref = fields.Char(readonly=True)
    backup_date = fields.Datetime("Backup time", readonly=True)
    tenant_id = fields.Many2one("saas.tenant", ondelete="set null", index=True, readonly=True)
    tenant_name = fields.Char(required=True, readonly=True)
    target_db = fields.Char("Target database", readonly=True)
    reason = fields.Text(readonly=True)
    state = fields.Selection(
        [("queued", "Queued"), ("staging", "Fetching backup"),
         ("loading", "Restoring"), ("verifying", "Verifying"),
         ("awaiting_host", "Waiting for the server"),
         ("done", "Succeeded"), ("failed", "Failed")],
        default="queued", required=True, index=True, readonly=True)
    requested_by = fields.Many2one("res.users", readonly=True,
                                   default=lambda self: self.env.uid)
    requested_at = fields.Datetime(readonly=True, default=fields.Datetime.now)
    state_since = fields.Datetime(readonly=True, default=fields.Datetime.now)
    started_at = fields.Datetime(readonly=True)
    finished_at = fields.Datetime(readonly=True)
    message = fields.Text(readonly=True)
    upload_rel = fields.Char(readonly=True)          # import: uploaded file, data_dir-relative
    # ---- verification evidence ----
    sql_errors = fields.Integer("SQL errors", readonly=True)
    table_count = fields.Integer(readonly=True)
    module_count = fields.Integer("Installed modules", readonly=True)
    user_count = fields.Integer(readonly=True)
    attachment_count = fields.Integer("Files expected", readonly=True)
    fs_file_count = fields.Integer("Files restored", readonly=True)
    smoke_ok = fields.Boolean("Smoke test passed", readonly=True)

    # ------------------------------------------------------------------
    @api.model
    def _data_dir(self):
        return odoo.tools.config["data_dir"]

    def _set_state(self, state, **vals):
        self.write(dict(vals, state=state, state_since=fields.Datetime.now()))

    def _staging_rel(self):
        self.ensure_one()
        return os.path.join(STAGING_REL, "r%d" % self.id)

    def _staging_abs(self):
        return os.path.join(self._data_dir(), self._staging_rel())

    def _notify(self, message):
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"title": _("Backups"), "message": message,
                           "type": "info", "sticky": False,
                           "next": {"type": "ir.actions.act_window_close"}}}

    # ------------------------------------------------------------------
    # Creation
    # ------------------------------------------------------------------
    @api.model
    def _check_target(self, dbname):
        if not DB_NAME_RE.match(dbname or ""):
            raise UserError(_(
                "'%s' is not a valid database name: 3 to 63 characters, lowercase "
                "letters, digits and _ only, starting with a letter.", dbname))
        Tenant = self.env["saas.tenant"]
        if Tenant.sudo().search_count([("name", "=", dbname)]) or \
                Tenant._database_exists_named(dbname):
            raise UserError(_("A database named %s already exists. Restore and "
                              "import never overwrite a database: pick a new name.",
                              dbname))
        busy = self.sudo().search_count([
            ("target_db", "=", dbname),
            ("state", "not in", ("done", "failed"))])
        if busy:
            raise UserError(_("Another operation is already restoring into %s.", dbname))

    @api.model
    def _queue(self, backup, kind, target_db=None, reason=None):
        tenant = backup._tenant() if kind != "verify" else (
            backup.tenant_id or self.env["saas.tenant"].search(
                [("name", "=", backup.tenant_name)], limit=1))
        if kind == "verify":
            if backup.verify_state == "verifying":
                raise UserError(_("This backup is already being verified."))
            target_db = "vfy_%s_%s" % (backup.tenant_name, fields.Datetime.now().strftime("%Y%m%d%H%M%S"))
        if kind in ("restore_new", "verify"):
            self._check_target(target_db)
        op = self.sudo().create({
            "kind": kind, "backup_id": backup.id, "backup_ref": backup.ref_key,
            "backup_date": backup.backup_date,
            "tenant_id": tenant.id if tenant else False,
            "tenant_name": backup.tenant_name, "target_db": target_db,
            "reason": reason or False,
            "state": "awaiting_host" if kind == "restore_prod" else "queued",
        })
        if kind == "verify":
            backup.sudo().write({"verify_state": "verifying", "verify_message": False})
        if kind == "restore_prod":
            op._write_prod_request()
        if tenant:
            tenant._log({"restore_new": "restore_queued", "verify": "verify_queued",
                         "restore_prod": "prod_restore_requested"}[kind],
                        "%s -> %s" % (backup.ref_key, target_db or tenant.name))
        op._trigger()
        return op

    @api.model
    def _queue_import(self, tenant, filename, data, target_db, reason=None):
        self._check_target(target_db)
        limit_mb = int(self.env["ir.config_parameter"].sudo().get_param(
            "msolutions_saas.import_max_mb", 2048))
        if len(data) > limit_mb * 1024 * 1024:
            raise UserError(_("The file is larger than the %s MB import limit.", limit_mb))
        ext = os.path.splitext(filename or "")[1].lower()
        if ext not in (".zip", ".sql", ".dump"):
            raise UserError(_("Upload an Odoo backup .zip (dump.sql + filestore/), "
                              "a plain .sql dump or a pg_dump custom-format .dump."))
        op = self.sudo().create({
            "kind": "import", "tenant_id": tenant.id if tenant else False,
            "tenant_name": tenant.name if tenant else target_db,
            "target_db": target_db, "reason": reason or False, "state": "queued"})
        rel = os.path.join(IMPORT_REL, "i%d" % op.id, "upload" + ext)
        path = os.path.join(self._data_dir(), rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        op.upload_rel = rel
        if tenant:
            tenant._log("import_queued", "%s -> %s" % (filename, target_db))
        op._trigger()
        return op

    def _trigger(self):
        cron = self.env.ref("msolutions_saas.cron_process_restores", raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    # ------------------------------------------------------------------
    # Production replacement: request for the host, result from the host
    # ------------------------------------------------------------------
    def _write_prod_request(self):
        self.ensure_one()
        b = self.backup_id
        payload = {
            "id": self.id, "tenant": self.tenant_name, "ref_key": self.backup_ref,
            "source": b.source if b else "", "snapshot_id": (b.restic_snapshot_id or "") if b else "",
            "date": b.backup_date.strftime("%Y-%m-%d") if b and b.backup_date else "",
            "requested_by": self.requested_by.login, "reason": self.reason or "",
            # The host MUST: back up the current DB + filestore, enable the
            # maintenance map, restore, verify, switch, and only then report ok.
            "steps": ["backup_current", "maintenance_on", "restore", "verify",
                      "switch", "maintenance_off"],
        }
        self._write_json(PROD_SPOOL_REL, "%d.json" % self.id, payload)

    def _write_json(self, rel_dir, fname, payload):
        spool = os.path.join(self._data_dir(), rel_dir)
        os.makedirs(spool, exist_ok=True)
        final = os.path.join(spool, fname)
        tmp = final + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(payload, fh)
        os.replace(tmp, final)

    @api.model
    def _results(self, rel_dir, prefix=""):
        folder = os.path.join(self._data_dir(), rel_dir)
        if not os.path.isdir(folder):
            return
        for fn in sorted(os.listdir(folder)):
            if not fn.endswith(".json") or not fn.startswith(prefix):
                continue
            try:
                with open(os.path.join(folder, fn)) as fh:
                    yield json.load(fh)
            except Exception:  # noqa: BLE001
                continue

    def _collect_prod_results(self):
        for res in self._results(PROD_RESULT_REL):
            op = self.browse(res.get("id")).exists()
            if not op or op.kind != "restore_prod" or op.state != "awaiting_host":
                continue
            ok = res.get("status") == "ok"
            op._finish(ok, res.get("message") or (_("Production restored and verified by the server")
                                                   if ok else _("The server reported a failure")))

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------
    @api.model
    def _cron_tick(self):
        self.env["saas.tenant"]._assert_control_plane()
        self._collect_prod_results()
        self._collect_staged()
        self._watchdog()
        # 1) ask the host to stage the next queued backup
        for op in self.search([("state", "=", "queued"),
                               ("kind", "in", ("restore_new", "verify"))], limit=5):
            op._request_staging()
        # 2) load one ready operation (restores are heavy: one per tick)
        op = self._claim()
        if op:
            op._run_load()

    def _request_staging(self):
        self.ensure_one()
        b = self.backup_id
        if not b:
            return self._finish(False, _("The backup no longer exists in the registry."))
        self._set_state("staging", started_at=fields.Datetime.now())
        self._write_json(RESTORE_SPOOL_REL, "r%d.json" % self.id, {
            "id": self.id, "tenant": b.tenant_name, "staging_rel": self._staging_rel(),
            "ref_key": b.ref_key, "source": b.source,
            "date": b.backup_date.strftime("%Y-%m-%d") if b.backup_date else "",
            "snapshot_id": b.restic_snapshot_id or "",
            # verify: the host restores it in an isolated container, never here
            "verify": self.kind == "verify",
        })
        self.env.cr.commit()

    def _collect_staged(self):
        for res in self._results(RESTORE_RESULT_REL, prefix="r"):
            op = self.browse(res.get("id")).exists()
            if not op or op.state != "staging":
                continue
            if res.get("status") != "ok":
                op._finish(False, _("The server could not fetch the backup: %s",
                                    (res.get("message") or "")[:300]))
                continue
            if op.kind == "verify":
                op._finish_isolated_check(res.get("verified"))
                continue
            op._set_state("loading", message=res.get("message") or False)
            self.env.cr.commit()

    def _finish_isolated_check(self, check):
        """A verification ran on the host, in a throw-away container with no
        network: record its figures. A host without that check fails the
        verification; it never falls back to loading the production DB server."""
        self.ensure_one()
        self._cleanup_files()
        if not isinstance(check, dict):
            return self._finish(False, _("The server did not run the isolated restore check; "
                                         "nothing was loaded into the database server."))
        ok = check.get("ok") is True
        self.write({"table_count": int(check.get("tables") or 0),
                    "module_count": int(check.get("modules") or 0),
                    "user_count": int(check.get("users") or 0),
                    "attachment_count": int(check.get("attachments") or 0),
                    "fs_file_count": int(check.get("files") or 0),
                    "smoke_ok": ok})
        self._finish(ok, str(check.get("message") or "")[:500])

    def _claim(self):
        self.env.cr.execute("""
            SELECT id FROM saas_backup_restore
             WHERE (state = 'loading' AND kind = 'restore_new')
                OR (state = 'queued' AND kind = 'import')
             ORDER BY requested_at, id FOR UPDATE SKIP LOCKED LIMIT 1""")
        row = self.env.cr.fetchone()
        return self.browse(row[0]) if row else self.browse()

    def _watchdog(self):
        cut = fields.Datetime.now() - timedelta(hours=STUCK_HOURS)
        for op in self.search([("state", "in", ("staging", "loading", "verifying")),
                               ("state_since", "<", cut)]):
            op._finish(False, _("No progress for %s hours: the server step did not "
                                "answer. Nothing was changed on production.", STUCK_HOURS))

    # ------------------------------------------------------------------
    # Load + verify (runs in the cron worker, as the provisioning role)
    # ------------------------------------------------------------------
    def _run_load(self):
        self.ensure_one()
        if self.state == "queued":           # import: no host staging needed
            self._set_state("loading", started_at=fields.Datetime.now())
        self.env.cr.commit()
        created = False
        try:
            sql_path, fs_dir, dump_kind = self._source_files()
            if self._db_exists():
                raise UserError(_("Database %s already exists; nothing was overwritten.",
                                  self.target_db))
            if self.kind == "import":
                self._assert_safe_import(sql_path, dump_kind)
            self._create_db()
            created = True
            errors = self._load(sql_path, dump_kind)
            if fs_dir and os.path.isdir(fs_dir):
                shutil.copytree(fs_dir, odoo.tools.config.filestore(self.target_db),
                                dirs_exist_ok=True)
            self._set_state("verifying", sql_errors=errors)
            self.env.cr.commit()
            ok, msg = self._verify()
            if ok and self.kind != "verify":
                self._neutralize_and_publish()
                msg = "%s %s" % (msg, self.env._("Crons and mail servers are switched off in this copy."))
        except Exception as exc:  # noqa: BLE001 -- any failure is reported, never hidden
            _logger.exception("SaaS: restore operation %s failed", self.id)
            ok, msg = False, str(exc)[:500]
        if created and (not ok or self.kind == "verify"):
            # a half-restored database is never left behind, and verification
            # databases are throw-away
            self._drop_target()
        self._cleanup_files()
        self._finish(ok, msg)

    # An uploaded file is untrusted: psql would run its meta-commands (backslash-connect
    # to another tenant's database, backslash-! shell commands) and either format can carry
    # SQL that reaches outside the new database. Only data/schema SQL is accepted.
    _UNSAFE_SQL = re.compile(
        r"^\s*(DROP|ALTER|CREATE)\s+(DATABASE|ROLE|USER|SUBSCRIPTION|PUBLICATION|SERVER|TABLESPACE)\b"
        r"|^\s*(COPY\s+.*\b(TO|FROM)\s+PROGRAM\b|LOAD\b|SET\s+(ROLE|SESSION\s+AUTHORIZATION)\b)",
        re.I)
    _SAFE_META = re.compile(r"^\\(\.|restrict\s+\S+|unrestrict\s+\S+)\s*$")

    def _assert_safe_import(self, path, dump_kind):
        """Refuse an uploaded dump that does anything but build tables and data."""
        if dump_kind == "custom":
            env, args = self._pg_env_args()
            proc = subprocess.run(["pg_restore", "--no-owner", "--no-acl", "-f", "-", path],
                                  env=env, capture_output=True, timeout=3600)
            if proc.returncode:
                raise UserError(_("The file is not a valid PostgreSQL dump."))
            lines = proc.stdout.decode(errors="replace").splitlines()
        else:
            with open(path, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        in_copy = False
        for n, line in enumerate(lines, 1):
            if in_copy:
                in_copy = line != "\\."
                continue
            if re.match(r"^COPY\s.*\bFROM\s+stdin;\s*$", line, re.I):
                in_copy = True
                continue
            if line.lstrip().startswith("\\") and not self._SAFE_META.match(line.strip()):
                raise UserError(_("Refused: line %(n)s holds a psql command (%(cmd)s). "
                                  "Only plain schema and data dumps can be imported.",
                                  n=n, cmd=line.strip()[:40]))
            if self._UNSAFE_SQL.match(line):
                raise UserError(_("Refused: line %(n)s acts outside the new database (%(cmd)s).",
                                  n=n, cmd=line.strip()[:60]))

    def _db_exists(self):
        named = self.env["saas.tenant"]._database_exists_named
        return named(self.target_db) or named(self._work_db())

    def _work_db(self):
        """The database the dump is loaded into. vfy_* (verification) and rst_*
        (restore/import in progress) are hidden from Odoo by saas_dbfilter, so no
        cron or request can run in a copy before it is neutralized."""
        if self.target_db.startswith("vfy_"):
            return self.target_db
        return ("rst_" + self.target_db)[:63]

    def _neutralize_and_publish(self):
        """A restored copy must never act as the original: crons off, outgoing and
        incoming mail servers off (Odoo's own per-module neutralization + explicit
        safety updates), then rename the work database to its final name."""
        from odoo.modules.neutralize import neutralize_database
        work = self._work_db()
        conn = odoo.sql_db.db_connect(work)
        with closing(conn.cursor()) as tcr:
            neutralize_database(tcr)
            tcr.execute("UPDATE ir_cron SET active = false")
            tcr.execute("UPDATE ir_mail_server SET active = false")
            tcr.execute("SELECT to_regclass('fetchmail_server')")
            if tcr.fetchone()[0]:
                tcr.execute("UPDATE fetchmail_server SET active = false")
            tcr.commit()
        if work == self.target_db:
            return
        odoo.sql_db.close_db(work)
        pg = odoo.sql_db.db_connect("postgres")
        with closing(pg.cursor()) as cr:
            cr._cnx.autocommit = True
            cr.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                       "WHERE datname = %s AND pid <> pg_backend_pid()", (work,))
            cr.execute(odoo.tools.SQL("ALTER DATABASE %s RENAME TO %s",
                                      odoo.tools.SQL.identifier(work),
                                      odoo.tools.SQL.identifier(self.target_db)))

    def _source_files(self):
        """(sql_or_dump_path, filestore_dir_or_None, 'sql'|'custom')."""
        self.ensure_one()
        if self.kind != "import":
            staging = self._staging_abs()
            sql = os.path.join(staging, "dump.sql")
            if not os.path.exists(sql) or os.path.getsize(sql) < 4096:
                raise UserError(_("The fetched dump is missing or too small."))
            return sql, os.path.join(staging, "filestore"), "sql"
        upload = os.path.join(self._data_dir(), self.upload_rel or "")
        if not os.path.exists(upload):
            raise UserError(_("The uploaded file is gone."))
        if upload.endswith(".dump"):
            return upload, None, "custom"
        if upload.endswith(".sql"):
            return upload, None, "sql"
        return self._unpack_zip(upload)

    def _unpack_zip(self, path):
        out = os.path.join(os.path.dirname(path), "unpacked")
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            if bad:
                raise UserError(_("The zip is corrupt (first bad member: %s).", bad))
            names = zf.namelist()
            for n in names:                  # zip-slip guard
                if n.startswith("/") or ".." in n.split("/"):
                    raise UserError(_("Refusing a zip with unsafe path %s.", n))
            if "dump.sql" not in names:
                raise UserError(_("The zip has no dump.sql (expected an Odoo backup zip)."))
            if "manifest.json" in names:
                manifest = json.loads(zf.read("manifest.json") or b"{}")
                major = str(manifest.get("major_version") or manifest.get("version") or "")
                if major and not major.startswith(odoo.release.major_version):
                    raise UserError(_("This backup is from Odoo %(theirs)s; this platform "
                                      "runs %(ours)s.", theirs=major,
                                      ours=odoo.release.major_version))
            zf.extractall(out)
        fs = os.path.join(out, "filestore")
        return os.path.join(out, "dump.sql"), fs if os.path.isdir(fs) else None, "sql"

    def _pg_env_args(self):
        cfg = odoo.tools.config
        env = dict(os.environ)
        if cfg.get("db_password"):
            env["PGPASSWORD"] = cfg["db_password"]
        if cfg.get("db_sslmode"):
            env["PGSSLMODE"] = cfg["db_sslmode"]
        args = []
        if cfg.get("db_host"):
            args += ["--host", cfg["db_host"]]
        if cfg.get("db_port"):
            args += ["--port", str(cfg["db_port"])]
        if cfg.get("db_user"):
            args += ["--username", cfg["db_user"]]
        return env, args

    def _create_db(self):
        pg = odoo.sql_db.db_connect("postgres")
        with closing(pg.cursor()) as cr:
            cr._cnx.autocommit = True
            cr.execute(odoo.tools.SQL(
                "CREATE DATABASE %s ENCODING 'UTF8' TEMPLATE template0",
                odoo.tools.SQL.identifier(self._work_db())))

    def _load(self, path, dump_kind):
        """Load the dump; returns the number of SQL errors (reported, and part of
        the verification -- a dump with errors is never marked verified)."""
        env, args = self._pg_env_args()
        if dump_kind == "custom":
            cmd = ["pg_restore", "--no-owner", "--no-acl", "--dbname", self._work_db()] + args + [path]
        else:
            cmd = ["psql", "--quiet", "--no-psqlrc", "-v", "ON_ERROR_STOP=0",
                   "--dbname", self._work_db(), "--file", path] + args
        proc = subprocess.run(cmd, env=env, capture_output=True, timeout=4 * 3600)
        err = proc.stderr.decode(errors="replace")
        errors = len([ln for ln in err.splitlines() if "ERROR:" in ln])
        if errors:
            _logger.warning("SaaS: restore %s: %d SQL errors, first: %s", self.id, errors,
                            next((ln for ln in err.splitlines() if "ERROR:" in ln), "")[:300])
        return errors

    def _verify(self):
        """Integrity + smoke checks on the restored database, by raw SQL."""
        conn = odoo.sql_db.db_connect(self._work_db())
        with closing(conn.cursor()) as tcr:
            tcr.execute("SELECT count(*) FROM information_schema.tables "
                       "WHERE table_schema = 'public'")
            tables = tcr.fetchone()[0]
            tcr.execute("SELECT count(*) FROM ir_module_module WHERE state = 'installed'")
            modules = tcr.fetchone()[0]
            tcr.execute("SELECT count(*) FROM res_users WHERE active")
            users = tcr.fetchone()[0]
            tcr.execute("SELECT count(DISTINCT store_fname) FROM ir_attachment "
                       "WHERE store_fname IS NOT NULL AND store_fname <> ''")
            expected = tcr.fetchone()[0]
            tcr.execute("SELECT store_fname FROM ir_attachment WHERE store_fname IS NOT "
                       "NULL AND store_fname <> '' ORDER BY id DESC LIMIT 20")
            sample = [r[0] for r in tcr.fetchall()]
        fs_root = odoo.tools.config.filestore(self.target_db)
        files = sum(len(f) for _r, _d, f in os.walk(fs_root)) if os.path.isdir(fs_root) else 0
        missing = [s for s in sample if not os.path.exists(os.path.join(fs_root, s))]
        self.write({"table_count": tables, "module_count": modules, "user_count": users,
                    "attachment_count": expected, "fs_file_count": files})
        problems = []
        if self.sql_errors:
            problems.append(self.env._("%s SQL errors while loading", self.sql_errors))
        if tables < 50 or modules < 1 or users < 1:
            problems.append(self.env._("the database looks empty (tables %(t)s, modules %(m)s, users %(u)s)",
                              t=tables, m=modules, u=users))
        if files < expected:
            problems.append(self.env._("filestore mismatch: %(f)s files for %(e)s attachments",
                              f=files, e=expected))
        if missing:
            problems.append(self.env._("%s recent attachments missing from the filestore", len(missing)))
        self.smoke_ok = not problems
        if problems:
            return False, "; ".join(problems)
        return True, self.env._("Restored and verified: %(t)s tables, %(m)s modules, %(u)s users, "
                       "%(f)s files.", t=tables, m=modules, u=users, f=files)

    def _drop_target(self):
        """Drop ONLY a database this operation created (never a tenant)."""
        name = self.target_db
        if not name or self.env["saas.tenant"].sudo().search_count([("name", "=", name)]):
            return
        try:
            pg = odoo.sql_db.db_connect("postgres")
            for db in {name, self._work_db()}:
                odoo.sql_db.close_db(db)
                with closing(pg.cursor()) as cr:
                    cr._cnx.autocommit = True
                    cr.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                               "WHERE datname = %s AND pid <> pg_backend_pid()", (db,))
                    cr.execute(odoo.tools.SQL("DROP DATABASE IF EXISTS %s",
                                              odoo.tools.SQL.identifier(db)))
            shutil.rmtree(odoo.tools.config.filestore(name), ignore_errors=True)
        except Exception:  # noqa: BLE001
            _logger.exception("SaaS: could not drop temporary database %s", name)

    def _cleanup_files(self):
        """Staged / uploaded copies of customer data never stay on disk."""
        root = self._data_dir()
        for rel in (self._staging_rel(),
                    os.path.dirname(self.upload_rel) if self.upload_rel else None):
            if not rel:
                continue
            path = os.path.join(root, rel)
            if path.startswith(os.path.join(root, STAGING_REL) + os.sep) or \
                    path.startswith(os.path.join(root, IMPORT_REL) + os.sep):
                shutil.rmtree(path, ignore_errors=True)

    def _finish(self, ok, message):
        self.ensure_one()
        self._set_state("done" if ok else "failed", message=message,
                        finished_at=fields.Datetime.now())
        if self.kind == "verify" and self.backup_id:
            self.backup_id.sudo().write({
                "verify_state": "verified" if ok else "failed",
                "verified_at": fields.Datetime.now(), "verify_message": (message or "")[:250]})
        if self.tenant_id:
            action = {"restore_new": "restore", "verify": "verify", "import": "import",
                      "restore_prod": "prod_restore"}[self.kind]
            self.tenant_id._log("%s_%s" % (action, "ok" if ok else "failed"),
                                "%s: %s" % (self.target_db or self.tenant_name, (message or "")[:400]))
        self.env.cr.commit()
