from odoo import api, fields, models, _
from odoo.exceptions import UserError


class MsChequeDeposit(models.Model):
    _name = 'ms.cheque.deposit'
    _description = 'Cheque Deposit Slip'
    _inherit = ['mail.thread']
    _check_company_auto = True

    name = fields.Char(default='/', readonly=True, copy=False, tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    journal_id = fields.Many2one('account.journal', string='Bank account', required=True,
                                 domain="[('type', '=', 'bank')]", check_company=True, tracking=True)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    state = fields.Selection([('draft', 'Draft'), ('deposited', 'Deposited'), ('cancelled', 'Cancelled')],
                             default='draft', required=True, tracking=True)
    pick_ids = fields.Many2many(
        'ms.cheque', 'ms_cheque_deposit_pick_rel', 'deposit_id', 'cheque_id',
        string='Cheques in the safe', copy=False,
        domain="[('state', '=', 'in_safe'), ('cheque_type', '=', 'in'), ('company_id', '=', company_id)]",
        help='Received cheques that are in the safe and go to this deposit slip.')
    cheque_ids = fields.One2many('ms.cheque', 'deposit_id', string='Cheques',
                                 domain="[('cheque_type', '=', 'in'), ('state', '=', 'in_safe')]")
    amount_total = fields.Monetary(compute='_compute_total', currency_field='currency_id')
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id', readonly=True)
    cheque_count = fields.Integer(compute='_compute_total')

    @api.depends('cheque_ids.amount')
    def _compute_total(self):
        for slip in self:
            slip.amount_total = sum(slip.cheque_ids.mapped('amount'))
            slip.cheque_count = len(slip.cheque_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('ms.cheque.deposit') or '/'
        return super().create(vals_list)

    def action_deposit(self):
        for slip in self:
            if slip.state != 'draft':
                raise UserError(_('Only a draft deposit slip can be confirmed.'))
            slip.pick_ids.write({'deposit_id': slip.id})
            if not slip.cheque_ids:
                raise UserError(_('Add at least one cheque to the deposit slip.'))
            for cheque in slip.cheque_ids:
                cheque.action_deposit_now()
                cheque._ms_post(_('Cheques deposited for collection'), [
                    (cheque._ms_company_account('ms_acc_under_collection_id'), False, cheque.amount, 0),
                    (cheque._ms_company_account('ms_acc_notes_receivable_id'), False, 0, cheque.amount),
                ], slip.date)
                cheque.with_context(ms_cheque_system=True).write({
                    'state': 'under_collection', 'journal_id': slip.journal_id.id, 'deposit_date': slip.date})
                cheque.message_post(body=_('Deposited in %s.', slip.name))
            slip.state = 'deposited'
            slip.message_post(body=_('Deposit slip confirmed with %s cheque(s).', len(slip.cheque_ids)))
        return True

    def action_cancel(self):
        for slip in self:
            if slip.state == 'deposited' and any(c.state != 'under_collection' for c in slip.cheque_ids):
                raise UserError(_('Some cheques of %s are already collected or bounced.', slip.name))
            if slip.state == 'deposited':
                # Undo the deposit: back to the safe with a reversing entry (Dr Notes receivable / Cr Under collection).
                for cheque in slip.cheque_ids:
                    cheque._ms_post(_('Deposit slip %s cancelled', slip.name), [
                        (cheque._ms_company_account('ms_acc_notes_receivable_id'), False, cheque.amount, 0),
                        (cheque._ms_company_account('ms_acc_under_collection_id'), False, 0, cheque.amount),
                    ])
                    cheque.with_context(ms_cheque_system=True).write({
                        'state': 'in_safe', 'deposit_date': False, 'deposit_id': False})
                    cheque.message_post(body=_('Back in the safe: deposit slip %s cancelled.', slip.name))
            else:
                slip.cheque_ids.write({'deposit_id': False})
            slip.state = 'cancelled'
        return True
