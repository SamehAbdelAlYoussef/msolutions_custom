from urllib.parse import urlsplit

from odoo import api, fields, models


class CrmLead(models.Model):
    _inherit = "crm.lead"

    sw_case_study_id = fields.Many2one(
        "sameh.case.study", "Project of Origin", compute="_compute_sw_case_study_id", store=True,
        index="btree_not_null", help="The project the visitor was reading before sending the form.")

    @api.depends("ss_source_url")
    def _compute_sw_case_study_id(self):
        Work = self.env["sameh.case.study"].sudo().with_context(active_test=False)
        for lead in self:
            parts = urlsplit(lead.ss_source_url or "").path.strip("/").split("/")
            # /work/<slug>, with or without the language in front
            slug = parts[-1] if len(parts) in (2, 3) and parts[-2] == "work" else False
            lead.sw_case_study_id = Work.search([("slug", "=", slug)], limit=1) if slug else False
