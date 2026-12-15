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
            'invoice_policy': 'delivery',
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

    def _process(self, picking, quantity):
        picking.move_ids.quantity = quantity
        picking.move_ids.picked = True
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')

    def _return(self, picking, quantity):
        wizard = self.env['stock.return.picking'].with_context(
            active_id=picking.id, active_ids=picking.ids, active_model='stock.picking').create({})
        wizard.product_return_moves.quantity = quantity
        returned = self.env['stock.picking'].browse(wizard.action_create_returns()['res_id'])
        self._process(returned, quantity)

    def _delivered_order(self):
        order = self._order()
        order.with_user(self.manager).action_confirm()
        self._process(order.picking_ids, 2.0)
        return order

    def _click(self, order):
        """ Click the button as the form shows it: only there when there is something to invoice. """
        self.assertTrue(order.can_create_invoice)
        action = order.with_user(self.manager).action_create_invoice_direct()
        self.assertEqual(action['res_model'], 'account.move')
        return self.env['account.move'].browse(action['res_id'])

    def test_invoice_only_after_delivery(self):
        order = self._order()
        self.assertFalse(order.is_delivery_done)
        order.with_user(self.manager).action_confirm()
        self.assertFalse(order.is_delivery_done)
        with self.assertRaises(UserError):
            order.action_create_invoice_direct()
        self.assertNotEqual(order.picking_ids.state, 'done')
        self._process(order.picking_ids, 2.0)
        invoice = self._click(order)
        self.assertEqual(invoice, order.invoice_ids)
        self.assertEqual((invoice.move_type, invoice.state, invoice.amount_total), ('out_invoice', 'draft', 200.0))

    def test_full_return_creates_credit_note(self):
        order = self._delivered_order()
        self._click(order).action_post()
        self.assertFalse(order.can_create_invoice)
        self._return(order.picking_ids, 2.0)
        refund = self._click(order)
        self.assertEqual((refund.move_type, refund.state, refund.amount_total), ('out_refund', 'draft', 200.0))
        self.assertEqual(order.order_line.qty_delivered, 0.0)
        refund.action_post()
        self.assertFalse(order.can_create_invoice, "nothing is left to invoice")

    def test_partial_return_credits_the_returned_part(self):
        order = self._delivered_order()
        self._click(order).action_post()
        self._return(order.picking_ids, 1.0)
        refund = self._click(order)
        self.assertEqual((refund.move_type, refund.amount_total), ('out_refund', 100.0))

    def test_return_before_invoicing_leaves_nothing_to_invoice(self):
        order = self._delivered_order()
        self._return(order.picking_ids, 2.0)
        self.assertFalse(order.can_create_invoice)
        with self.assertRaises(UserError):
            order.action_create_invoice_direct()
        self.assertFalse(order.invoice_ids)

    def test_services_are_invoiced_with_the_delivered_order(self):
        transport = self.env['product.product'].create({
            'name': 'Transport', 'type': 'service', 'invoice_policy': 'delivery', 'list_price': 30.0, 'taxes_id': False,
        })
        order = self._order()
        order.order_line = [Command.create({'product_id': transport.id, 'product_uom_qty': 1.0})]
        order.with_user(self.manager).action_confirm()
        self.assertFalse(order.can_create_invoice)
        self._process(order.picking_ids, 2.0)
        invoice = self._click(order)
        self.assertEqual(invoice.amount_total, 230.0)
        invoice.action_post()
        self._return(order.picking_ids, 2.0)
        self.assertEqual(self._click(order).amount_total, 200.0, "only the returned goods are refunded")

    def test_paid_percent_is_net_of_refunds(self):
        order = self._order()
        for payment_type, percent in (('inbound', 100.0), ('outbound', 0.0)):
            self.env['account.payment'].create({
                'partner_id': order.partner_id.id, 'payment_type': payment_type,
                'amount': order.amount_total, 'sale_order_id': order.id,
            }).action_post()
            order.invalidate_recordset()
            self.assertEqual(order.amount_paid_percent, percent)

    def test_remaining_button_opens_payments_and_refunds(self):
        order = self._order()
        payments = self.env['account.payment'].create([{
            'partner_id': order.partner_id.id, 'payment_type': payment_type, 'amount': 50.0, 'sale_order_id': order.id,
        } for payment_type in ('inbound', 'outbound')])
        action = order.action_open_so_remaining()
        self.assertEqual(self.env[action['res_model']].search(action['domain']), payments)

    def test_waits_for_backorder(self):
        order = self._order()
        order.with_user(self.manager).action_confirm()
        self._process(order.picking_ids, 1.0)
        self.assertFalse(order.is_delivery_done)

    def test_cancelled_delivery_is_not_a_delivery(self):
        order = self._order()
        order.with_user(self.manager).action_confirm()
        order.picking_ids.action_cancel()
        self.assertFalse(order.is_delivery_done)
