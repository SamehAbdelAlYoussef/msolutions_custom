from odoo import fields, models


class CrmLead(models.Model):
    _inherit = "crm.lead"

    ss_service_id = fields.Many2one("sameh.service", "Service of Interest", index="btree_not_null")
    ss_source_url = fields.Char("Page of Origin", help="The page the visitor was reading before sending the form.")
