from lxml import etree

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestInvoiceAfterDelivery(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': "Customer"})
        cls.goods, cls.service = cls.env['product.product'].create([
            {'name': "Goods", 'type': 'consu', 'is_storable': True, 'list_price': 100.0, 'taxes_id': False},
            {'name': "Service", 'type': 'service', 'invoice_policy': 'order', 'list_price': 50.0, 'taxes_id': False},
        ])
        cls.env['stock.quant']._update_available_quantity(
            cls.goods, cls.env.ref('stock.stock_location_stock'), 10.0)

    def _order(self, product):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 2.0})],
        })

    def _deliver(self, picking, quantity):
        picking.move_ids.quantity = quantity
        picking.move_ids.picked = True
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_invoice_only_after_delivery(self):
        order = self._order(self.goods)
        self.assertFalse(order.is_delivery_validated, "quotation")
        order.action_confirm()
        self.assertFalse(order.is_delivery_validated, "confirmed, not delivered")
        with self.assertRaises(UserError):
            order.action_create_invoice_direct()
        self.assertNotEqual(order.picking_ids.state, 'done', "the button must not deliver the order")
        self._deliver(order.picking_ids, 2.0)
        self.assertTrue(order.is_delivery_validated)
        order.action_create_invoice_direct()
        self.assertEqual(order.invoice_ids.state, 'posted')

    def test_waits_for_backorder(self):
        order = self._order(self.goods)
        order.action_confirm()
        self._deliver(order.picking_ids, 1.0)
        backorder = order.picking_ids.filtered(lambda p: p.state != 'done')
        self.assertTrue(backorder)
        self.assertFalse(order.is_delivery_validated)
        self._deliver(backorder, 1.0)
        self.assertTrue(order.is_delivery_validated)

    def test_cancelled_delivery_is_not_a_delivery(self):
        order = self._order(self.goods)
        order.action_confirm()
        order.picking_ids.action_cancel()
        self.assertFalse(order.is_delivery_validated)

    def test_service_order_needs_no_delivery(self):
        order = self._order(self.service)
        self.assertFalse(order.is_delivery_validated)
        order.action_confirm()
        self.assertTrue(order.is_delivery_validated)

    def test_button_visibility_rule(self):
        arch = etree.fromstring(self.env['sale.order'].get_view(view_type='form')['arch'])
        button = arch.xpath("//button[@name='action_create_invoice_direct']")
        self.assertEqual(len(button), 1)
        self.assertIn('not is_delivery_validated', button[0].get('invisible'))
