from datetime import date, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

IN_STATES = [
    ('draft', 'Draft'), ('in_safe', 'In safe'), ('under_collection', 'Under collection'),
    ('collected', 'Collected'), ('bounced', 'Bounced'), ('endorsed', 'Endorsed to supplier'),
    ('returned', 'Returned to customer'), ('cancelled', 'Cancelled'),
]
OUT_STATES = [
    ('draft', 'Draft'), ('approved', 'Approved'), ('issued', 'Issued (number reserved)'),
    ('delivered', 'Delivered'), ('paid', 'Paid by bank'), ('bounced', 'Rejected by bank'),
    ('refunded', 'Refunded by payee'), ('replaced', 'Replaced'), ('cancelled', 'Cancelled'),
]
# Same list as the 'Open' filter: nothing is left to happen to these cheques.
CLOSED_STATES = ('collected', 'paid', 'cancelled', 'refunded', 'replaced', 'returned')
PROTECTED = ('amount', 'cheque_number', 'due_date', 'issue_date', 'partner_id', 'journal_id')
AGE_BUCKETS = [('not_due', 'Not due'), ('0_30', '0-30 days late'), ('31_60', '31-60 days late'),
               ('61_90', '61-90 days late'), ('90_plus', 'Over 90 days late')]


class MsCheque(models.Model):
    _name = 'ms.cheque'
    _description = 'Cheque'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True
    _order = 'due_date, id'

    name = fields.Char(string='Internal reference', default='/', readonly=True, copy=False, tracking=True)
    cheque_type = fields.Selection([('in', 'Received (receivable)'), ('out', 'Issued (payable)')],
                                   required=True, default=lambda s: s.env.context.get('default_cheque_type', 'in'),
                                   tracking=True)
    state = fields.Selection(
        list(dict(IN_STATES + OUT_STATES).items()), default='draft', tracking=True, copy=False, index=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True)
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id', store=True, readonly=True)
    cheque_number = fields.Char(string='Cheque number', copy=False, tracking=True, index=True,
                                help='Received: as printed on the cheque. Issued: taken from the cheque book.')
    book_id = fields.Many2one('ms.cheque.book', string='Cheque book', copy=False, check_company=True,
                              domain="[('journal_id', '=', journal_id)]")
    journal_id = fields.Many2one('account.journal', string='Company bank account', required=True,
                                 domain="[('type', '=', 'bank')]", check_company=True, tracking=True)
    bank_id = fields.Many2one('res.bank', string='Drawn on bank')
    bank_branch = fields.Char(string='Branch')
    partner_id = fields.Many2one('res.partner', string='Customer / Supplier', required=True, tracking=True,
                                 index=True)
    drawer_name = fields.Char(string='Drawer / payee name', help='Can differ from the partner (third-party cheque).')
    amount = fields.Monetary(required=True, currency_field='currency_id', tracking=True)
    amount_words = fields.Char(compute='_compute_amount_words', string='Amount in words')
    issue_date = fields.Date(string='Issue date', required=True, default=fields.Date.context_today, tracking=True)
    received_date = fields.Date(string='Received / delivered on', required=True,
                                default=fields.Date.context_today, tracking=True)
    due_date = fields.Date(string='Due date', required=True, tracking=True, index=True)
    days_left = fields.Integer(compute='_compute_days_left', search='_search_days_left', string='Days to due')
    is_postdated = fields.Boolean(compute='_compute_days_left', store=True, string='Post-dated')
    age_bucket = fields.Selection(AGE_BUCKETS, string='Aging', copy=False, index=True,
                                  compute='_compute_age_bucket', store=True,
                                  help='Open cheques only. Set when the cheque is saved and refreshed every day.')
    memo = fields.Char(string='Memo')
    image_front = fields.Binary(string='Front image', attachment=True)
    image_back = fields.Binary(string='Back image', attachment=True)
    invoice_id = fields.Many2one('account.move', string='Linked invoice / bill', copy=False,
                                 domain="[('move_type', 'in', ('out_invoice', 'in_invoice')), ('state', '=', 'posted')]",
                                 check_company=True)
    expense_account_id = fields.Many2one('account.account', string='Expense account (optional, issued cheques)',
                                         check_company=True)
    deposit_id = fields.Many2one('ms.cheque.deposit', string='Deposit slip', copy=False)
    deposit_date = fields.Date(string='Deposited on', copy=False)
    collect_date = fields.Date(string='Collected / cleared on', copy=False)
    endorsed_partner_id = fields.Many2one('res.partner', string='Endorsed to supplier', copy=False)
    bounce_count = fields.Integer(string='Bounce count', copy=False, default=0, tracking=True)
    bounce_reason = fields.Char(string='Bounce / rejection reason', copy=False)
    bounce_fees = fields.Monetary(string='Bank bounce fees', currency_field='currency_id', copy=False)
    cancel_reason = fields.Char(string='Cancellation reason', copy=False)
    replaces_id = fields.Many2one('ms.cheque', string='Replaces', copy=False)
    replaced_by_id = fields.Many2one('ms.cheque', string='Replaced by', copy=False)
    user_id = fields.Many2one('res.users', string='Responsible', default=lambda s: s.env.user, tracking=True)
    move_ids = fields.One2many('account.move', 'ms_cheque_id', string='Journal entries')
    delivery_move_id = fields.Many2one('account.move', string='Delivery entry', copy=False)

    _ms_cheque_amount_positive = models.Constraint(
        'CHECK(amount > 0)', 'The cheque amount must be greater than zero.')

    # ------------------------------------------------------------------ compute / constraints
    @api.depends('amount', 'currency_id')
    def _compute_amount_words(self):
        for cheque in self:
            cheque.amount_words = cheque.currency_id.amount_to_text(cheque.amount) if cheque.currency_id else ''

    @api.depends('due_date', 'state')
    def _compute_age_bucket(self):
        today = fields.Date.context_today(self)
        for cheque in self:
            open_ = cheque.due_date and cheque.state not in CLOSED_STATES
            cheque.age_bucket = self._ms_bucket(cheque.due_date, today) if open_ else False

    @api.depends('due_date', 'received_date')
    def _compute_days_left(self):
        today = fields.Date.context_today(self)
        for cheque in self:
            cheque.days_left = (cheque.due_date - today).days if cheque.due_date else 0
            cheque.is_postdated = bool(cheque.due_date and cheque.received_date
                                       and cheque.due_date > cheque.received_date)

    def _search_days_left(self, operator, value):
        # days_left = due_date - today, so compare due_date with today + value.
        today = fields.Date.context_today(self)
        return [('due_date', operator, today + timedelta(days=value))]

    @api.constrains('issue_date', 'due_date')
    def _check_dates(self):
        for cheque in self:
            if cheque.due_date < cheque.issue_date:
                raise ValidationError(_('The due date cannot be before the issue date.'))

    @api.constrains('cheque_type', 'cheque_number')
    def _check_number(self):
        for cheque in self:
            if cheque.cheque_type == 'in' and not cheque.cheque_number:
                raise ValidationError(_('Enter the cheque number as printed on the received cheque.'))

    @api.constrains('cheque_type', 'bank_id', 'cheque_number', 'drawer_name', 'journal_id', 'state')
    def _check_duplicate(self):
        for cheque in self.filtered(lambda c: c.cheque_number and c.state != 'cancelled'):
            if cheque.cheque_type == 'in':
                domain = [('cheque_type', '=', 'in'), ('cheque_number', '=', cheque.cheque_number),
                          ('bank_id', '=', cheque.bank_id.id), ('drawer_name', '=', cheque.drawer_name)]
            else:
                domain = [('cheque_type', '=', 'out'), ('cheque_number', '=', cheque.cheque_number),
                          ('journal_id', '=', cheque.journal_id.id)]
            domain += [('id', '!=', cheque.id), ('state', '!=', 'cancelled')]
            if self.search_count(domain):
                raise ValidationError(_('Cheque number %s already exists for this bank account.', cheque.cheque_number))

    def write(self, vals):
        if not self.env.context.get('ms_cheque_system'):
            locked = [f for f in PROTECTED if f in vals]
            if locked:
                for cheque in self.filtered(lambda c: c.state not in ('draft', 'approved')):
                    raise UserError(_('Cheque %s is confirmed: %s cannot be changed. Cancel it or reverse it instead.',
                                      cheque.name, ', '.join(locked)))
        return super().write(vals)

    def unlink(self):
        for cheque in self:
            if cheque.state not in ('draft', 'cancelled') or cheque.move_ids:
                raise UserError(_('A confirmed cheque cannot be deleted. Cancel it instead.'))
        return super().unlink()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'ms.cheque.in' if vals.get('cheque_type', 'in') == 'in' else 'ms.cheque.out') or '/'
        cheques = super().create(vals_list)
        for cheque in cheques.filtered(lambda c: c.cheque_type == 'in'):
            months = cheque.company_id.ms_cheque_old_receipt_months
            if months and cheque.issue_date and cheque.received_date and \
                    (cheque.received_date - cheque.issue_date).days > months * 30:
                cheque.message_post(body=_('Warning: received more than %s months after its issue date.', months))
        return cheques

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _ms_bucket(due, today):
        late = (today - due).days
        if late <= 0:
            return 'not_due'
        if late <= 30:
            return '0_30'
        if late <= 60:
            return '31_60'
        if late <= 90:
            return '61_90'
        return '90_plus'

    def _ms_check_group(self, xmlid, message):
        if not self.env.user.has_group(xmlid):
            raise UserError(message)


    def _ms_company_account(self, field):
        self.ensure_one()
        account = self.company_id[field]
        if not account:
            from ..hooks import ensure_cheque_accounts
            ensure_cheque_accounts(self.company_id)
            account = self.company_id[field]
        if not account:
            raise UserError(_('Set the cheque accounts in Settings (Cheques tab of the company) first.'))
        return account

    def _ms_general_journal(self):
        self.ensure_one()
        journal = self.env['account.journal'].search(
            [('type', '=', 'general'), ('company_id', '=', self.company_id.id)], limit=1)
        if not journal:
            raise UserError(_('No miscellaneous journal found for this company.'))
        return journal

    def _ms_post(self, label, lines, move_date=None):
        """lines: list of (account, partner, debit, credit). Creates and posts one entry linked to the cheque."""
        self.ensure_one()
        if self.currency_id != self.company_id.currency_id:
            raise UserError(_('Foreign-currency cheques are not supported in this version.'))
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': self._ms_general_journal().id,
            'date': move_date or fields.Date.context_today(self),
            'ref': '%s - %s' % (self.name, label),
            'ms_cheque_id': self.id,
            'company_id': self.company_id.id,
            'line_ids': [(0, 0, {
                'name': label, 'account_id': account.id,
                'partner_id': partner.id if partner else False,
                'debit': debit, 'credit': credit,
            }) for account, partner, debit, credit in lines],
        })
        move.action_post()
        return move

    def _ms_set_state(self, state, message=None, **vals):
        for cheque in self:
            cheque.with_context(ms_cheque_system=True).write(dict(vals, state=state))
            if message:
                cheque.message_post(body=message)

    def _ms_partner_receivable(self):
        self.ensure_one()
        return self.partner_id.property_account_receivable_id

    def _ms_partner_payable(self, partner=None):
        partner = partner or self.partner_id
        return partner.property_account_payable_id

    def _ms_check_state(self, *states):
        for cheque in self:
            if cheque.state not in states:
                raise UserError(_('Cheque %(name)s is "%(state)s", this action needs one of: %(need)s.',
                                  name=cheque.name, state=dict(self._fields['state'].selection).get(cheque.state),
                                  need=', '.join(states)))

    def _ms_check_type(self, cheque_type):
        for cheque in self:
            if cheque.cheque_type != cheque_type:
                raise UserError(_('This action is only for %s cheques.', dict(self._fields['cheque_type'].selection)[cheque_type]))

    def _ms_guard(self, cheque_type, *states):
        """Common guard for every lifecycle step: right cheque type and an allowed starting state."""
        self._ms_check_type(cheque_type)
        self._ms_check_state(*states)

    # ------------------------------------------------------------------ received cheques (in)
    def action_receive(self):
        """Draft -> In safe. Dr Notes receivable / Cr Customer."""
        self._ms_guard('in', 'draft')
        for cheque in self:
            cheque._ms_post(_('Cheque received'), [
                (cheque._ms_company_account('ms_acc_notes_receivable_id'), False, cheque.amount, 0),
                (cheque._ms_partner_receivable(), cheque.partner_id, 0, cheque.amount),
            ], cheque.received_date)
        self._ms_set_state('in_safe', _('Received into the safe.'))

    def action_deposit_now(self):
        """Used by the deposit slip. Dr Cheques under collection / Cr Notes receivable."""
        self._ms_guard('in', 'in_safe')
        for cheque in self:
            if cheque.due_date > fields.Date.context_today(cheque):
                cheque._ms_check_group('ms_cash.group_ms_cash_manager',
                                       _('Depositing a cheque before its due date needs the Finance Manager.'))
                cheque.message_post(body=_('Warning: deposited before its due date (%s) with Finance Manager approval.', cheque.due_date))

    def action_collect(self):
        """Under collection -> Collected by bank. Dr Bank / Cr Under collection."""
        self._ms_guard('in', 'under_collection')
        for cheque in self:
            cheque._ms_post(_('Cheque collected'), [
                (cheque.journal_id.default_account_id, False, cheque.amount, 0),
                (cheque._ms_company_account('ms_acc_under_collection_id'), False, 0, cheque.amount),
            ])
        self._ms_set_state('collected', _('Collected by the bank.'), collect_date=fields.Date.context_today(self))

    def action_collect_cash(self):
        """In safe -> Collected directly in cash. Dr Cash / Cr Notes receivable."""
        self._ms_guard('in', 'in_safe')
        for cheque in self:
            cheque._ms_post(_('Cheque cashed directly'), [
                (cheque.journal_id.default_account_id, False, cheque.amount, 0),
                (cheque._ms_company_account('ms_acc_notes_receivable_id'), False, 0, cheque.amount),
            ])
        self._ms_set_state('collected', _('Cashed directly from the drawer.'),
                           collect_date=fields.Date.context_today(self))

    def action_redeposit(self):
        """Bounced -> Under collection again. Reverses the bounce entry, limited by company setting."""
        self._ms_guard('in', 'bounced')
        for cheque in self:
            limit = cheque.company_id.ms_cheque_max_redeposit
            if cheque.bounce_count > limit:
                raise UserError(_('Cheque %(name)s has reached the re-deposit limit (%(limit)s).', name=cheque.name, limit=limit))
            cheque._ms_post(_('Cheque re-deposited'), [
                (cheque._ms_company_account('ms_acc_under_collection_id'), False, cheque.amount, 0),
                (cheque._ms_partner_receivable(), cheque.partner_id, 0, cheque.amount),
            ])
        self._ms_set_state('under_collection', _('Re-deposited after bounce.'))

    def _ms_bounce_in(self, date_, reason, fees):
        """Under collection -> Bounced. Dr Customer / Cr Under collection; fees Dr bank charges / Cr bank."""
        self._ms_check_state('under_collection')
        for cheque in self:
            cheque._ms_post(_('Cheque bounced: %s', reason), [
                (cheque._ms_partner_receivable(), cheque.partner_id, cheque.amount, 0),
                (cheque._ms_company_account('ms_acc_under_collection_id'), False, 0, cheque.amount),
            ], date_)
            if fees:
                cheque._ms_post(_('Bank bounce fees'), [
                    (cheque._ms_company_account('ms_acc_bank_charges_id'), False, fees, 0),
                    (cheque.journal_id.default_account_id, False, 0, fees),
                ], date_)
            cheque._ms_set_state('bounced', _('Bounced: %s', reason), bounce_reason=reason,
                                 bounce_fees=fees, bounce_count=cheque.bounce_count + 1)

    def action_return_to_customer(self):
        """In safe or bounced -> Returned to customer. Dr Customer / Cr Notes receivable (only from safe)."""
        self._ms_guard('in', 'in_safe', 'bounced')
        for cheque in self:
            if cheque.state == 'in_safe':
                cheque._ms_post(_('Cheque returned to customer'), [
                    (cheque._ms_partner_receivable(), cheque.partner_id, cheque.amount, 0),
                    (cheque._ms_company_account('ms_acc_notes_receivable_id'), False, 0, cheque.amount),
                ])
        self._ms_set_state('returned', _('Returned to the customer.'))

    def action_endorse(self):
        """In safe -> Endorsed to supplier. Dr Supplier / Cr Notes receivable."""
        self._ms_guard('in', 'in_safe')
        for cheque in self:
            if not cheque.endorsed_partner_id:
                raise UserError(_('Choose the supplier the cheque is endorsed to.'))
            cheque._ms_post(_('Cheque endorsed to supplier'), [
                (cheque._ms_partner_payable(cheque.endorsed_partner_id), cheque.endorsed_partner_id, cheque.amount, 0),
                (cheque._ms_company_account('ms_acc_notes_receivable_id'), False, 0, cheque.amount),
            ])
        self._ms_set_state('endorsed', _('Endorsed to a supplier.'))

    # ------------------------------------------------------------------ issued cheques (out)
    def action_approve(self):
        """Draft -> Approved. Above the company limit only the Finance Manager can approve."""
        self._ms_guard('out', 'draft')
        self._ms_check_group('ms_cash.group_ms_cash_accountant', _('Only accountants can approve payable cheques.'))
        for cheque in self:
            if cheque.amount > cheque.company_id.ms_cheque_approval_limit:
                cheque._ms_check_group('ms_cash.group_ms_cash_manager',
                                       _('Amount %s is above the approval limit: the Finance Manager must approve it.', cheque.amount))
        self._ms_set_state('approved', _('Approved.'))

    def action_issue(self):
        """Approved -> Issued. Reserves the next number from the cheque book."""
        self._ms_guard('out', 'approved')
        for cheque in self:
            book = cheque.book_id or self.env['ms.cheque.book']._ms_active_book(cheque.journal_id)
            if not book:
                raise UserError(_('No active cheque book for %s. Create and activate one first.', cheque.journal_id.display_name))
            number = book._ms_take_number()
            cheque.with_context(ms_cheque_system=True).write({'book_id': book.id, 'cheque_number': number})
        self._ms_set_state('issued', _('Issued, number reserved from the cheque book.'))

    def action_deliver(self):
        """Issued -> Delivered to payee. Dr Supplier (or expense) / Cr Notes payable."""
        self._ms_guard('out', 'issued')
        for cheque in self:
            debit_account = cheque.expense_account_id or cheque._ms_partner_payable()
            cheque.delivery_move_id = cheque._ms_post(_('Cheque delivered to payee'), [
                (debit_account, cheque.partner_id if not cheque.expense_account_id else False, cheque.amount, 0),
                (cheque._ms_company_account('ms_acc_notes_payable_id'), False, 0, cheque.amount),
            ], cheque.received_date)
        self._ms_set_state('delivered', _('Delivered to the payee.'))

    def action_pay(self):
        """Delivered -> Paid by bank on clearing. Dr Notes payable / Cr Bank."""
        self._ms_guard('out', 'delivered')
        for cheque in self:
            cheque._ms_post(_('Cheque paid by bank'), [
                (cheque._ms_company_account('ms_acc_notes_payable_id'), False, cheque.amount, 0),
                (cheque.journal_id.default_account_id, False, 0, cheque.amount),
            ])
        self._ms_set_state('paid', _('Paid by the bank.'), collect_date=fields.Date.context_today(self))

    def _ms_reverse_delivery(self, label):
        for cheque in self.filtered('delivery_move_id'):
            cheque.delivery_move_id._reverse_moves(
                default_values_list=[{'ref': label, 'ms_cheque_id': cheque.id}], cancel=True)

    def _ms_out_reverse(self, state, message, reason=False):
        self._ms_guard('out', 'delivered')
        for cheque in self:
            cheque._ms_reverse_delivery(message)
        vals = {'bounce_reason': reason} if reason else {}
        self._ms_set_state(state, message, **vals)

    def action_refund(self):
        """Delivered -> Refunded by payee. Reverses the delivery entry."""
        self._ms_out_reverse('refunded', _('Refunded by the payee (delivery entry reversed).'))

    def action_replace(self):
        """Delivered -> Replaced: reverse delivery, mark old, create a new cheque draft linked to it."""
        self._ms_guard('out', 'delivered', 'issued')
        for cheque in self:
            if cheque.state == 'delivered':
                cheque._ms_reverse_delivery(_('Replaced cheque: delivery reversed'))
            new = cheque.copy({
                'cheque_type': 'out', 'state': 'draft', 'cheque_number': False, 'book_id': False,
                'replaces_id': cheque.id, 'deposit_date': False, 'collect_date': False,
                'bounce_count': 0, 'bounce_reason': False,
            })
            cheque.with_context(ms_cheque_system=True).write({'state': 'replaced', 'replaced_by_id': new.id})
            cheque.message_post(body=_('Replaced by %s.', new.name))
            new.message_post(body=_('Replaces %s.', cheque.name))
        return True

    def _ms_reject_out(self, reason):
        self._ms_out_reverse('bounced', _('Rejected by the bank: %s', reason), reason=reason)

    # ------------------------------------------------------------------ cancellations
    def action_cancel_request(self):
        """Opens the cancel/bounce wizard; see ms.cheque.action.wizard."""
        return {'type': 'ir.actions.act_window', 'res_model': 'ms.cheque.action.wizard',
                'view_mode': 'form', 'target': 'new', 'context': {'default_cheque_id': self.id,
                                                                  'default_action_type': 'cancel'}}

    def action_bounce_request(self):
        return {'type': 'ir.actions.act_window', 'res_model': 'ms.cheque.action.wizard',
                'view_mode': 'form', 'target': 'new', 'context': {'default_cheque_id': self.id,
                                                                  'default_action_type': 'bounce'}}

    def _ms_cancel(self, reason):
        for cheque in self:
            if cheque.state == 'draft':
                cheque._ms_set_state('cancelled', _('Cancelled: %s', reason), cancel_reason=reason)
                continue
            if cheque.cheque_type == 'out' and cheque.state in ('approved', 'issued'):
                # Issued but not delivered: no entry. The number stays recorded as cancelled, never reused.
                cheque._ms_set_state('cancelled', _('Cancelled before delivery: %s', reason), cancel_reason=reason)
                continue
            cheque._ms_check_group('ms_cash.group_ms_cash_manager',
                                   _('Cancelling a confirmed cheque needs the Finance Manager (reversing entry).'))
            if cheque.state not in ('in_safe', 'under_collection', 'bounced', 'endorsed', 'returned'):
                raise UserError(_('Cheque %s cannot be cancelled in its current state. Use refund or replace.', cheque.name))
            if cheque.deposit_id and cheque.state == 'under_collection':
                cheque.deposit_id = False
            for move in cheque.move_ids.filtered(lambda m: m.state == 'posted'):
                move._reverse_moves(default_values_list=[{'ref': _('Cancellation of %s', cheque.name)}], cancel=True)
            cheque._ms_set_state('cancelled', _('Cancelled with reversing entries: %s', reason), cancel_reason=reason)


    # ------------------------------------------------------------------ views helpers
    def action_open_moves(self):
        return {'type': 'ir.actions.act_window', 'name': _('Journal entries'), 'res_model': 'account.move',
                'view_mode': 'list,form', 'domain': [('ms_cheque_id', 'in', self.ids)]}

    @api.model
    def _cron_refresh_aging(self):
        # The bucket depends on today's date, so every open cheque is recomputed once a day.
        self.search([('state', 'not in', CLOSED_STATES)])._compute_age_bucket()
