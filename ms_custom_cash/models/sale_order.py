from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    partner_id = fields.Many2one(
        domain="[('type', '=', 'contact'), '|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    partner_shipping_id = fields.Many2one(
        domain="[('type', '=', 'delivery'), ('id', 'child_of', partner_id)]")

    ms_second_payment_date = fields.Date(string='Second payment date', copy=False)
    ms_last_payment_date = fields.Date(string='Last payment date', copy=False)
    ms_salesperson_ids = fields.Many2many(
        'res.users', 'ms_sale_order_salesperson_rel', 'order_id', 'user_id', string='Sales team members')
    ms_discount_approver_id = fields.Many2one('res.users', string='Discount approved by', copy=False)
    ms_discount_type = fields.Selection([('percent', 'Percent'), ('fixed', 'Fixed amount')],
                                        string='Discount type', copy=False)
    ms_discount_reason = fields.Char(string='Discount reason', copy=False)

    @api.constrains('order_line', 'ms_discount_approver_id', 'ms_discount_type',
                    'ms_discount_reason')
    def _check_discount_approval(self):
        for order in self:
            if any(line.discount > 0 for line in order.order_line):
                missing = []
                if not order.ms_discount_approver_id:
                    missing.append(_('approver'))
                if not order.ms_discount_type:
                    missing.append(_('discount type'))
                if not order.ms_discount_reason:
                    missing.append(_('reason'))
                if missing:
                    raise ValidationError(_('A discount needs an approver, a type and a reason. Missing: %s',
                                            ', '.join(missing)))

    @api.constrains('ms_second_payment_date', 'ms_last_payment_date')
    def _check_payment_dates(self):
        for order in self:
            if order.ms_second_payment_date and order.ms_last_payment_date and \
                    order.ms_last_payment_date < order.ms_second_payment_date:
                raise ValidationError(_('The last payment date cannot be before the second payment date.'))

    def _prepare_invoice(self):
        return {**super()._prepare_invoice(),
                'ms_second_payment_date': self.ms_second_payment_date,
                'ms_last_payment_date': self.ms_last_payment_date}


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    @api.constrains('discount')
    def _check_ms_discount_approval(self):
        self.order_id._check_discount_approval()


class SaleOrderOpenAmount(models.Model):
    _inherit = 'sale.order'

    ms_open_amount = fields.Monetary(string='Open amount', compute='_compute_ms_open_amount',
                                     currency_field='currency_id', compute_sudo=True)

    @api.depends('amount_total', 'invoice_ids.amount_residual', 'invoice_ids.state')
    def _compute_ms_open_amount(self):
        """Order total, less what is paid on its invoices and its advance payments not used on an invoice yet."""
        payments = self.env['account.payment'].search([
            ('sale_order_id', 'in', self.ids), ('state', 'in', ('in_process', 'paid'))])
        for order in self:
            invoices = order.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state == 'posted')
            paid = sum(inv.amount_total - inv.amount_residual for inv in invoices)
            for payment in payments.filtered(lambda p: p.sale_order_id == order):
                if payment.move_id:
                    paid -= sum(payment.move_id.line_ids.filtered(
                        lambda l: l.account_id.account_type == 'asset_receivable').mapped('amount_residual_currency'))
                else:
                    paid += payment.amount if payment.payment_type == 'inbound' else -payment.amount
            order.ms_open_amount = max(order.amount_total - paid, 0.0)


class SaleOrderBouncedCheque(models.Model):
    _inherit = 'sale.order'

    @api.onchange('partner_id')
    def _onchange_ms_bounced_cheque(self):
        if self.partner_id and self.partner_id.ms_open_bounced_count:
            return {'warning': {'title': _('Open bounced cheque'), 'message': _(
                '%s has an open bounced cheque. Check before selling on credit.', self.partner_id.name)}}

    def action_confirm(self):
        for order in self:
            if order.company_id.ms_cheque_block_credit_bounced and order.partner_id.ms_open_bounced_count:
                raise UserError(_('%s has an open bounced cheque: credit sales are blocked by company settings.',
                                  order.partner_id.name))
        return super().action_confirm()
