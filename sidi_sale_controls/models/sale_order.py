from odoo import _, api, fields, models
from odoo.exceptions import UserError

FREE_CONFIRM_GROUP = 'sales_orders_payment_follow.group_modify_confirm_percent'


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    is_delivery_done = fields.Boolean(
        string="Delivery Done",
        compute='_compute_is_delivery_done',
        help="The order is delivered and none of its transfers is still waiting to be processed.",
    )

    can_create_invoice = fields.Boolean(
        compute='_compute_can_create_invoice',
        help="The order is delivered and something is left to invoice or to refund.",
    )

    @api.depends('state', 'picking_ids.state', 'picking_ids.picking_type_code', 'order_line.product_id.type')
    def _compute_is_delivery_done(self):
        for order in self:
            pickings = order.picking_ids.filtered(lambda p: p.state != 'cancel')
            has_goods = 'consu' in order.order_line.product_id.mapped('type')
            delivered = any(p.picking_type_code in ('outgoing', 'dropship') for p in pickings)
            order.is_delivery_done = (
                order.state == 'sale'
                and all(p.state == 'done' for p in pickings)
                and (delivered or not has_goods)
            )

    @api.depends('is_delivery_done', 'invoice_status', 'order_line.qty_delivered', 'order_line.qty_invoiced')
    def _compute_can_create_invoice(self):
        for order in self:
            order.can_create_invoice = order.is_delivery_done and (
                order.invoice_status == 'to invoice' or bool(order._get_services_to_deliver())
            )

    def _get_services_to_deliver(self):
        """ Services invoiced on delivered quantities (e.g. transport) have no transfer to deliver them:
        they are delivered along with the order. """
        return self.order_line.filtered(
            lambda line: not line.display_type
            and line.product_id.type == 'service'
            and line.product_id.invoice_policy == 'delivery'
            and line.qty_delivered_method in ('manual', 'stock_move')
            and not line.qty_delivered
            and not line.qty_invoiced
        )

    def _check_paid_before_confirm(self):
        """ Users outside the free-confirm group need the order paid up to its
        "Confirm On (%)" before confirming it. """
        if self.env.su or self.env.user.has_group(FREE_CONFIRM_GROUP):
            return
        for order in self:
            required = order.amount_total * (order.confirm_on_percent or 100.0) / 100.0
            paid = order.so_payments - order.so_refunds
            if order.currency_id.compare_amounts(paid, required) < 0:
                raise UserError(_(
                    "The order %(order)s cannot be confirmed yet: %(paid)s is paid out of the %(required)s required.\n"
                    "Register the remaining payment first, or ask a user allowed to confirm unpaid orders.",
                    order=order.display_name,
                    paid=order.currency_id.format(paid),
                    required=order.currency_id.format(required),
                ))

    def action_confirm(self):
        self._check_paid_before_confirm()
        return super().action_confirm()

    def action_create_invoice_direct(self):
        """ Create the draft invoice of what is delivered, or the draft credit note of what is returned, and open it.

        The parent method is replaced on purpose: it delivers the order itself, posts the invoice, and marks
        returned goods as delivered again, which leaves nothing to refund.
        """
        self.ensure_one()
        if not self.is_delivery_done:
            raise UserError(_("Deliver the order %s before creating its invoice.", self.display_name))
        for line in self._get_services_to_deliver():
            line.qty_delivered = line.product_uom_qty
        return self.action_view_invoice(self._create_invoices(final=True))
