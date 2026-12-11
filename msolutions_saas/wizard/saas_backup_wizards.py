import base64

from odoo import _, api, fields, models
from odoo.exceptions import UserError

CONFIRM_WORD = "RESTORE"


class SaasBackupRestoreWizard(models.TransientModel):
    """Odoo.sh-style Restore dialog. Default and only one-click path: a NEW
    database. Replacing production is a separate, guarded request executed by
    the server (never by Odoo), and only reported as done when the server says so."""
    _name = "saas.backup.restore.wizard"
    _description = "Restore a backup"

    backup_id = fields.Many2one("saas.backup", required=True, readonly=True)
    tenant_name = fields.Char(related="backup_id.tenant_name")
    backup_date = fields.Datetime(related="backup_id.backup_date")
    odoo_version = fields.Char(related="backup_id.odoo_version")
    git_sha = fields.Char(related="backup_id.git_sha")
    size_display = fields.Char(related="backup_id.size_display")
    backup_type = fields.Selection(related="backup_id.backup_type")
    has_filestore = fields.Boolean(related="backup_id.has_filestore")
    verify_state = fields.Selection(related="backup_id.verify_state")
    mode = fields.Selection(
        [("new", "Restore into a new database (safe)"),
         ("prod", "Replace the production database")],
        default="new", required=True)
    target_db = fields.Char("New database name")
    include_filestore = fields.Boolean(default=True, readonly=True)
    confirm_text = fields.Char("Type RESTORE to confirm")
    prod_confirm_name = fields.Char("Type the customer name to confirm")
    reason = fields.Text()

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        backup = self.env["saas.backup"].browse(vals.get("backup_id"))
        if backup and "target_db" in fields_list:
            vals["target_db"] = "%s_restore_%s" % (
                backup.tenant_name, fields.Datetime.now().strftime("%Y%m%d_%H%M"))
        return vals

    def action_confirm(self):
        self.ensure_one()
        Tenant = self.env["saas.tenant"]
        Tenant._check_developer_group()
        Tenant._assert_control_plane()
        Op = self.env["saas.backup.restore"]
        if self.mode == "new":
            if (self.confirm_text or "").strip() != CONFIRM_WORD:
                raise UserError(_("Type %s to confirm the restore.", CONFIRM_WORD))
            op = Op._queue(self.backup_id, "restore_new",
                           target_db=(self.target_db or "").strip(), reason=self.reason)
            return op._notify(_("Restore queued into the new database %s. Production "
                                "is not touched. Follow it under Restore history.",
                                op.target_db))
        # production replacement
        if (self.prod_confirm_name or "").strip() != self.backup_id.tenant_name:
            raise UserError(_("Type the customer name (%s) exactly to replace production.",
                              self.backup_id.tenant_name))
        if not (self.reason or "").strip():
            raise UserError(_("A written reason is required to replace production."))
        op = Op._queue(self.backup_id, "restore_prod", reason=self.reason)
        return op._notify(_("Request sent to the server. It backs up the current "
                            "database first, puts %s in maintenance, restores and "
                            "verifies. The result appears in Restore history only "
                            "when the server confirms it.", op.tenant_name))


class SaasBackupImportWizard(models.TransientModel):
    _name = "saas.backup.import.wizard"
    _description = "Import a database"

    tenant_id = fields.Many2one("saas.tenant", readonly=True)
    upload = fields.Binary("Backup file", required=True, attachment=False)
    filename = fields.Char()
    target_db = fields.Char("New database name", required=True)
    reason = fields.Text()
    max_mb = fields.Integer(compute="_compute_max_mb")

    def _compute_max_mb(self):
        limit = int(self.env["ir.config_parameter"].sudo().get_param(
            "msolutions_saas.import_max_mb", 2048))
        for wiz in self:
            wiz.max_mb = limit

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        tenant = self.env["saas.tenant"].browse(vals.get("tenant_id"))
        if tenant and "target_db" in fields_list:
            vals["target_db"] = "%s_import_%s" % (
                tenant.name, fields.Datetime.now().strftime("%Y%m%d_%H%M"))
        return vals

    def action_import(self):
        self.ensure_one()
        Tenant = self.env["saas.tenant"]
        Tenant._check_developer_group()
        Tenant._assert_control_plane()
        if not self.upload:
            raise UserError(_("Choose a backup file to import."))
        op = self.env["saas.backup.restore"]._queue_import(
            self.tenant_id, self.filename, base64.b64decode(self.upload),
            (self.target_db or "").strip(), reason=self.reason)
        return op._notify(_("Import queued into the new database %s. No existing "
                            "database is replaced.", op.target_db))


class SaasBackupDownloadWizard(models.TransientModel):
    """Reuses the existing single-use, 1-hour, logged download link."""
    _name = "saas.backup.download.wizard"
    _description = "Download a backup"

    backup_id = fields.Many2one("saas.backup", required=True, readonly=True)
    tenant_name = fields.Char(related="backup_id.tenant_name")
    backup_date = fields.Datetime(related="backup_id.backup_date")
    size_display = fields.Char(related="backup_id.size_display")
    reason = fields.Text(required=True)

    def action_download(self):
        self.ensure_one()
        tenant = self.backup_id._tenant()
        res = tenant.action_prepare_download(self.reason, source="existing",
                                             backup_ref=self.backup_id.ref_key)
        return {"type": "ir.actions.act_url", "url": res["url"], "target": "new"}
