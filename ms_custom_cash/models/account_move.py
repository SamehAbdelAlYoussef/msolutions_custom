from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AccountMove(models.Model):
    _inherit = 'account.move'

    ms_second_payment_date = fields.Date(string='Second payment date', copy=False)
    ms_last_payment_date = fields.Date(string='Last payment date', copy=False)
    ms_branch_id = fields.Many2one('ms.branch', string='Branch', index=True,
                                   default=lambda s: s.env.user.ms_branch_id)

    @api.constrains('ms_second_payment_date', 'ms_last_payment_date')
    def _check_ms_payment_dates(self):
        for move in self:
            if move.ms_second_payment_date and move.ms_last_payment_date and \
                    move.ms_last_payment_date < move.ms_second_payment_date:
                raise ValidationError(_('The last payment date cannot be before the second payment date.'))
