from odoo import fields, models, _
from odoo.exceptions import UserError


class MsChequeActionWizard(models.TransientModel):
    _name = 'ms.cheque.action.wizard'
    _description = 'Cheque bounce / cancel'

    cheque_id = fields.Many2one('ms.cheque', required=True)
    action_type = fields.Selection([('bounce', 'Bounce / rejection'), ('cancel', 'Cancel')], required=True)
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    reason = fields.Char(string='Reason', required=True)
    fees = fields.Monetary(string='Bank bounce fees', currency_field='currency_id', default=0.0)
    currency_id = fields.Many2one('res.currency', related='cheque_id.currency_id')

    def action_confirm(self):
        self.ensure_one()
        cheque = self.cheque_id
        if self.action_type == 'bounce':
            if cheque.cheque_type == 'in':
                cheque._ms_bounce_in(self.date, self.reason, self.fees)
            else:
                cheque._ms_reject_out(self.reason)
        else:
            cheque._ms_cancel(self.reason)
        return {'type': 'ir.actions.act_window_close'}
