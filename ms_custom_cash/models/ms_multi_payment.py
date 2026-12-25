from odoo import api, fields, models, _
from odoo.exceptions import UserError


class MsMultiPaymentWizard(models.TransientModel):
    """One customer payment spread over several sales orders, by value or by percent.
    Each order gets its own payment, so that its paid amount and percent follow; what is already invoiced is reconciled."""
    _name = 'ms.multi.payment.wizard'
    _description = 'Pay several sales orders at once'

    partner_id = fields.Many2one('res.partner', string='Customer', required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    journal_id = fields.Many2one('account.journal', required=True, domain="[('type', 'in', ('bank', 'cash'))]")
    date = fields.Date(default=fields.Date.context_today, required=True)
    amount = fields.Monetary(required=True, currency_field='currency_id')
    currency_id = fields.Many2one('res.currency', compute='_compute_currency_id')
    memo = fields.Char(string='Reference')
    allocation = fields.Selection([('value', 'By amount'), ('percent', 'By percent')], default='value', required=True)
    line_ids = fields.One2many('ms.multi.payment.line', 'wizard_id', string='Sales orders')

    @api.depends('journal_id', 'company_id')
    def _compute_currency_id(self):
        for wizard in self:
            wizard.currency_id = wizard.journal_id.currency_id or wizard.company_id.currency_id

    @api.onchange('partner_id')
    def _onchange_partner(self):
        self.line_ids = [(5, 0, 0)]
        if self.partner_id:
            orders = self.env['sale.order'].search([
                ('partner_id', '=', self.partner_id.id), ('state', '!=', 'cancel'),
                ('company_id', '=', self.company_id.id)])
            self.line_ids = [(0, 0, {'order_id': o.id}) for o in orders if o.ms_open_amount > 0]

    def _ms_allocated_amounts(self):
        """{line: amount}, the last line of a split by percent taking the rounding difference."""
        self.ensure_one()
        currency = self.currency_id
        lines = self.line_ids.filtered(lambda l: l.allocated > 0)
        if not lines:
            raise UserError(_('Allocate the payment to at least one sales order.'))
        if len(lines.order_id) != len(lines):
            raise UserError(_('Each sales order can only be listed once.'))
        amounts = {line: currency.round(line.allocated) for line in lines}
        if self.allocation == 'percent':
            if abs(sum(lines.mapped('percent')) - 100) > 0.011:
                raise UserError(_('Percentages must add up to 100.'))
            amounts[lines[-1]] = currency.round(self.amount - sum(amounts[line] for line in lines[:-1]))
        total = sum(amounts.values())
        if currency.compare_amounts(total, self.amount):
            raise UserError(_('Allocated %(allocated)s does not equal the payment amount %(amount)s.',
                              allocated=currency.format(total), amount=currency.format(self.amount)))
        for line, amount in amounts.items():
            order = line.order_id
            if order.currency_id != currency or order.partner_id != self.partner_id:
                raise UserError(_('%s has another customer or currency than the payment.', order.name))
            if currency.compare_amounts(amount, order.ms_open_amount) > 0:
                raise UserError(_('%(order)s has only %(open)s left to pay.',
                                  order=order.name, open=currency.format(order.ms_open_amount)))
        return amounts

    def action_pay(self):
        self.ensure_one()
        payments = self.env['account.payment']
        for line, amount in self._ms_allocated_amounts().items():
            order = line.order_id
            payment = payments.create({
                'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': self.partner_id.id,
                'amount': amount, 'currency_id': self.currency_id.id, 'journal_id': self.journal_id.id,
                'date': self.date, 'sale_order_id': order.id,
                'memo': ' / '.join(filter(None, [self.memo, order.name])),
            })
            payment.action_post()
            if not payment.move_id:
                raise UserError(_('Set the outstanding account on the payment methods of journal %s first.',
                                  self.journal_id.name))
            invoices = order.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state == 'posted')
            payment_lines = payment.move_id.line_ids.filtered(
                lambda l: l.account_id.account_type == 'asset_receivable')
            for account in payment_lines.account_id:
                open_lines = (payment_lines | invoices.line_ids).filtered(
                    lambda l: l.account_id == account and not l.reconciled)
                if open_lines - payment_lines:
                    open_lines.reconcile()
            payments |= payment
        self.line_ids.order_id.invalidate_recordset(['ms_open_amount'])
        return {'type': 'ir.actions.act_window', 'name': _('Payments'), 'res_model': 'account.payment',
                'view_mode': 'list,form', 'domain': [('id', 'in', payments.ids)]}


class MsMultiPaymentLine(models.TransientModel):
    _name = 'ms.multi.payment.line'
    _description = 'Sales order allocation'

    wizard_id = fields.Many2one('ms.multi.payment.wizard', required=True, ondelete='cascade')
    order_id = fields.Many2one('sale.order', string='Sales order', required=True)
    open_amount = fields.Monetary(related='order_id.ms_open_amount', currency_field='currency_id')
    currency_id = fields.Many2one(related='wizard_id.currency_id')
    percent = fields.Float(string='Percent')
    value = fields.Monetary(string='Amount', currency_field='currency_id')
    allocated = fields.Monetary(compute='_compute_allocated', currency_field='currency_id', store=False)

    @api.depends('wizard_id.allocation', 'wizard_id.amount', 'percent', 'value')
    def _compute_allocated(self):
        for line in self:
            if line.wizard_id.allocation == 'percent':
                line.allocated = line.wizard_id.amount * line.percent / 100.0
            else:
                line.allocated = line.value
