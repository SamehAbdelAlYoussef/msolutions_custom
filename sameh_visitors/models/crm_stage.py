from odoo import fields, models


class CrmStage(models.Model):
    _inherit = "crm.stage"

    sv_stage = fields.Selection([
        ("interested", "Interested"), ("contacted", "Contacted"), ("quoted", "Quoted"),
    ], "Visitor Follow-up", help="The column of the visitor follow-up that shows leads of this stage. Won stages are always in Won.")
