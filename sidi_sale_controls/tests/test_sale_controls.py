from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged

GROUP = 'sales_orders_payment_follow.group_modify_confirm_percent'


@tagged('post_install', '-at_install')
class TestSaleControls(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.salesman = new_test_user(cls.env, login='sidi_salesman', groups='sales_team.group_sale_manager,stock.group_stock_user,account.group_account_invoice')
        cls.manager = new_test_user(cls.env, login='sidi_manager', groups='sales_team.group_sale_manager,stock.group_stock_user,account.group_account_invoice,%s' % GROUP)
        cls.partner = cls.env['res.partner'].create({'name': 'Sidi Customer'})
        cls.product = cls.env['product.product'].create({
            'name': 'Sidi Item', 'type': 'consu', 'is_storable': True, 'list_price': 100.0, 'taxes_id': False,
        })
        cls.env['stock.quant']._update_available_quantity(cls.product, cls.env.ref('stock.stock_location_stock'), 10.0)

    def _order(self):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 2.0, 'price_unit': 100.0})],
        })

    def _pay(self, order, amount):
        payment = self.env['account.payment'].create({
            'partner_id': self.partner.id, 'payment_type': 'inbound', 'partner_type': 'customer',
            'amount': amount, 'sale_order_id': order.id,
        })
        payment.action_post()
        self.assertIn(payment.state, ('in_process', 'paid'))

    def test_unpaid_order_blocked_for_regular_user(self):
        order = self._order()
        with self.assertRaises(UserError):
            order.with_user(self.salesman).action_confirm()
        self._pay(order, 150.0)
        order.invalidate_recordset()
        with self.assertRaises(UserError):
            order.with_user(self.salesman).action_confirm()
        self.assertEqual(order.state, 'draft')

    def test_fully_paid_order_confirms(self):
        order = self._order()
        self._pay(order, 200.0)
        order.invalidate_recordset()
        order.with_user(self.salesman).action_confirm()
        self.assertEqual(order.state, 'sale')

    def test_group_user_confirms_unpaid(self):
        order = self._order()
        order.with_user(self.manager).action_confirm()
        self.assertEqual(order.state, 'sale')

    def test_invoice_only_after_delivery(self):
        order = self._order()
        self.assertFalse(order.is_delivery_done)
        order.with_user(self.manager).action_confirm()
        self.assertFalse(order.is_delivery_done)
        with self.assertRaises(UserError):
            order.action_create_invoice_direct()
        picking = order.picking_ids
        self.assertNotEqual(picking.state, 'done')
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')
        order.invalidate_recordset()
        self.assertTrue(order.is_delivery_done)
        order.action_create_invoice_direct()
        self.assertTrue(order.invoice_ids)
