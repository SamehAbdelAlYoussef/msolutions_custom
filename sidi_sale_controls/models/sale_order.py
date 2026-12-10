from odoo import _, api, fields, models
from odoo.exceptions import UserError

FREE_CONFIRM_GROUP = 'sales_orders_payment_follow.group_modify_confirm_percent'


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    is_delivery_done = fields.Boolean(
        string="Delivery Done",
        compute='_compute_is_delivery_done',
        help="The order is confirmed and none of its transfers is still waiting to be processed.",
    )

    @api.depends('state', 'picking_ids.state')
    def _compute_is_delivery_done(self):
        for order in self:
            pickings = order.picking_ids.filtered(lambda p: p.state != 'cancel')
            order.is_delivery_done = order.state == 'sale' and all(p.state == 'done' for p in pickings)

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
        """ Invoicing comes after the delivery: never deliver from this button. """
        self.ensure_one()
        if not self.is_delivery_done:
            raise UserError(_("Deliver the order %s before creating its invoice.", self.display_name))
        return super().action_create_invoice_direct()
