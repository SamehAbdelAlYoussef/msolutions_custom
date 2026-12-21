from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    ms_cheque_id = fields.Many2one('ms.cheque', string='Cheque', index=True, copy=False, ondelete='set null')
