from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    is_delivery_validated = fields.Boolean(
        string="Delivery Validated",
        compute='_compute_is_delivery_validated',
        help="The order is delivered and none of its transfers is still waiting to be processed.",
    )

    @api.depends('state', 'picking_ids.state', 'picking_ids.picking_type_code', 'order_line.product_id.type')
    def _compute_is_delivery_validated(self):
        for order in self:
            pickings = order.picking_ids.filtered(lambda p: p.state != 'cancel')
            has_goods = 'consu' in order.order_line.product_id.mapped('type')
            delivered = any(p.picking_type_code in ('outgoing', 'dropship') for p in pickings)
            order.is_delivery_validated = (
                order.state == 'sale'
                and all(p.state == 'done' for p in pickings)
                and (delivered or not has_goods)
            )

    def action_create_invoice_direct(self):
        """ The parent method delivers the order itself: only reach it once there is nothing left to deliver. """
        self.ensure_one()
        if not self.is_delivery_validated:
            raise UserError(_("Validate the delivery of %s before creating its invoice.", self.display_name))
        return super().action_create_invoice_direct()
