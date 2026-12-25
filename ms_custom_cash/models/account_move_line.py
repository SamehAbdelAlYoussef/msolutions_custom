from odoo import fields, models


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    ms_branch_id = fields.Many2one(related='move_id.ms_branch_id', store=True, index=True, readonly=True)
