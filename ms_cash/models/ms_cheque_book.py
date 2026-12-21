from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class MsChequeBook(models.Model):
    _name = 'ms.cheque.book'
    _description = 'Cheque Book'
    _inherit = ['mail.thread']
    _check_company_auto = True
    _order = 'journal_id, start_number'

    name = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True)
    journal_id = fields.Many2one(
        'account.journal', string='Bank account (journal)', required=True,
        domain="[('type', '=', 'bank')]", check_company=True, tracking=True)
    prefix = fields.Char(string='Number prefix', help='Fixed characters before the number, e.g. NBE-')
    start_number = fields.Integer(string='First number', required=True, tracking=True)
    end_number = fields.Integer(string='Last number', required=True, tracking=True)
    digits = fields.Integer(string='Number of digits', required=True, default=6)
    last_issued = fields.Integer(string='Last issued number', readonly=True, copy=False)
    received_date = fields.Date(string='Received from bank', default=fields.Date.context_today)
    state = fields.Selection([
        ('new', 'New'), ('active', 'Active'), ('exhausted', 'Exhausted'), ('cancelled', 'Cancelled'),
    ], default='new', required=True, tracking=True, copy=False)
    cheque_ids = fields.One2many('ms.cheque', 'book_id', string='Cheques')
    used_count = fields.Integer(compute='_compute_counts', string='Used')
    remaining = fields.Integer(compute='_compute_counts', string='Unused left')
    next_number = fields.Char(compute='_compute_counts', string='Next number')

    _ms_book_range_positive = models.Constraint(
        'CHECK(start_number > 0 AND end_number >= start_number)',
        'The cheque range must start above zero and end after it starts.')
    _ms_book_digits = models.Constraint(
        'CHECK(digits BETWEEN 1 AND 15)', 'Number of digits must be between 1 and 15.')

    @api.constrains('start_number', 'end_number', 'journal_id', 'state')
    def _check_overlap(self):
        for book in self.filtered(lambda b: b.state != 'cancelled'):
            others = self.search([
                ('id', '!=', book.id), ('journal_id', '=', book.journal_id.id),
                ('state', '!=', 'cancelled'),
                ('start_number', '<=', book.end_number), ('end_number', '>=', book.start_number),
            ], limit=1)
            if others:
                raise ValidationError(_('The range of this cheque book overlaps book "%s".', others.name))

    @api.depends('start_number', 'end_number', 'last_issued', 'prefix', 'digits')
    def _compute_counts(self):
        for book in self:
            last = book.last_issued or (book.start_number - 1)
            book.used_count = max(last - book.start_number + 1, 0) if book.start_number else 0
            book.remaining = max(book.end_number - last, 0)
            book.next_number = book._ms_format(last + 1) if last < book.end_number else False

    def _ms_format(self, number):
        self.ensure_one()
        return '%s%s' % (self.prefix or '', str(number).zfill(self.digits or 1))

    def action_activate(self):
        for book in self:
            if book.state not in ('new', 'exhausted'):
                raise UserError(_('Only a new cheque book can be activated.'))
            other = self.search([
                ('id', '!=', book.id), ('journal_id', '=', book.journal_id.id), ('state', '=', 'active'),
            ], limit=1)
            if other and not self.env.user.has_group('ms_cash.group_ms_cash_manager'):
                raise UserError(_('Bank account %s already has an active cheque book. Only the Finance Manager can open a second one.', book.journal_id.display_name))
            book.state = 'active'
        return True

    def action_cancel_book(self):
        self.write({'state': 'cancelled'})

    def action_show_gaps(self):
        """Post the unused, un-cancelled numbers inside the used part of the range as a gap report."""
        for book in self:
            last = book.last_issued or (book.start_number - 1)
            used = set(book.cheque_ids.mapped('cheque_number'))
            gaps = [book._ms_format(n) for n in range(book.start_number, last + 1)
                    if book._ms_format(n) not in used]
            body = _('Gaps in %(book)s: %(gaps)s', book=book.name, gaps=', '.join(gaps) or _('none'))
            book.message_post(body=body)
        return True

    def _ms_take_number(self):
        """Reserve the next number. Called when a payable cheque is issued, never on draft."""
        self.ensure_one()
        self.env.cr.execute('SELECT id FROM ms_cheque_book WHERE id = %s FOR UPDATE', (self.id,))
        self.invalidate_recordset(['last_issued', 'state'])
        if self.state != 'active':
            raise UserError(_('Cheque book %s is not active.', self.name))
        nxt = (self.last_issued or self.start_number - 1) + 1
        if nxt > self.end_number:
            self.state = 'exhausted'
            raise UserError(_('Cheque book %s is exhausted.', self.name))
        self.last_issued = nxt
        if nxt == self.end_number:
            self.state = 'exhausted'
        return self._ms_format(nxt)

    @api.model
    def _ms_active_book(self, journal):
        return self.search([('journal_id', '=', journal.id), ('state', '=', 'active')], order='start_number', limit=1)
