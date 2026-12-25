from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged, TransactionCase


@tagged('post_install', '-at_install')
class TestMsCustomCash(TransactionCase):

    def test_contact_search_by_code_and_national_id(self):
        partner = self.env['res.partner'].create({'name': 'Search Target', 'ms_code': 'CSH-7781',
                                                  'ms_national_id': '29901011234567'})
        found = self.env['res.partner'].name_search('CSH-7781')
        self.assertIn(partner.id, [p[0] for p in found])
        partner.write({'country_id': self.env.ref('base.eg').id, 'phone': '+20 101 234 5678'})
        self.assertIn(partner.id, [p[0] for p in self.env['res.partner'].name_search('01012345678')])
        found = self.env['res.partner'].name_search('29901011234567')
        self.assertIn(partner.id, [p[0] for p in found])

    def test_discount_needs_approval_fields(self):
        partner = self.env['res.partner'].create({'name': 'Discount Customer'})
        product = self.env['product.product'].create({'name': 'Test item', 'list_price': 100})
        with self.assertRaises(ValidationError):
            self.env['sale.order'].create({'partner_id': partner.id, 'order_line': [(0, 0, {
                'product_id': product.id, 'product_uom_qty': 1, 'discount': 10})]})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'ms_discount_approver_id': self.env.user.id, 'ms_discount_type': 'percent',
            'ms_discount_reason': 'Repeat customer',
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': 1, 'discount': 10})]})
        with self.assertRaises(ValidationError):
            order.ms_discount_reason = False

    def test_payment_dates_order(self):
        partner = self.env['res.partner'].create({'name': 'Dates Customer'})
        with self.assertRaises(ValidationError):
            self.env['sale.order'].create({
                'partner_id': partner.id,
                'ms_second_payment_date': '2026-12-30', 'ms_last_payment_date': '2026-12-10'})


@tagged('post_install', '-at_install')
class TestMsCustomCashFlows(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env.user.write({'group_ids': [(4, cls.env.ref('account.group_account_manager').id)]})
        cls.income = cls.env['account.account'].create({
            'name': 'Test income', 'code': 'TSTINC1', 'account_type': 'income', 'company_ids': [(4, cls.company.id)]})
        cls.receivable = cls.env['account.account'].create({
            'name': 'Test rec 2', 'code': 'TSTREC2', 'account_type': 'asset_receivable', 'reconcile': True,
            'company_ids': [(4, cls.company.id)]})
        cls.bank_account = cls.env['account.account'].create({
            'name': 'Test bank 2', 'code': 'TSTBANK2', 'account_type': 'asset_cash', 'company_ids': [(4, cls.company.id)]})
        cls.outstanding = cls.env['account.account'].create({
            'name': 'Outstanding receipts', 'code': 'TSTOUT1', 'account_type': 'asset_current', 'reconcile': True,
            'company_ids': [(4, cls.company.id)]})
        cls.sale_journal = cls.env['account.journal'].create({
            'name': 'Test sales', 'code': 'TSAL', 'type': 'sale', 'company_id': cls.company.id,
            'default_account_id': cls.income.id})
        cls.bank_journal = cls.env['account.journal'].create({
            'name': 'Test bank 2', 'code': 'TBK2', 'type': 'bank', 'default_account_id': cls.bank_account.id,
            'company_id': cls.company.id})
        cls.bank_journal.inbound_payment_method_line_ids.payment_account_id = cls.outstanding
        cls.bank_journal.outbound_payment_method_line_ids.payment_account_id = cls.outstanding
        if not cls.env['account.journal'].search([('type', '=', 'general'), ('company_id', '=', cls.company.id)], limit=1):
            cls.env['account.journal'].create({
                'name': 'Miscellaneous 2', 'code': 'MISC2', 'type': 'general', 'company_id': cls.company.id})
        cls.customer = cls.env['res.partner'].create({
            'name': 'Flow Customer', 'phone': '01000000001', 'customer_rank': 1})
        cls.customer.with_company(cls.company).property_account_receivable_id = cls.receivable
        cls.product = cls.env['product.product'].create({
            'name': 'Flow product', 'list_price': 1000, 'type': 'consu', 'invoice_policy': 'order', 'taxes_id': [(5, 0, 0)]})

    def _order(self, amount=1000):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 1, 'price_unit': amount})]})
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.invoice_date = '2026-12-01'
        invoice.action_post()
        return order

    def test_branch_defaults_on_entries(self):
        branch = self.env['ms.branch'].create({'name': 'Cairo'})
        self.env.user.ms_branch_id = branch
        move = self.env['account.move'].create({'move_type': 'entry', 'journal_id': self.bank_journal.id})
        self.assertEqual(move.ms_branch_id, branch)

    def test_helpdesk_ticket_opens_repair(self):
        category = self.env['product.category'].create({'name': 'Repair cat', 'ms_for_repair': True})
        self.product.categ_id = category
        other = self.env['product.product'].create({'name': 'Other product', 'type': 'consu', 'categ_id':
                                                    self.env['product.category'].create({'name': 'Other cat'}).id})
        team = self.env['helpdesk.ticket.team'].create({'name': 'Repair desk', 'ms_auto_repair': True})
        ticket = self.env['helpdesk.ticket'].create({
            'name': 'Broken', 'description': 'Broken leg', 'team_id': team.id, 'partner_id': self.customer.id,
            'ms_previous_product_ids': [(6, 0, (self.product | other).ids)]})
        self.assertEqual(ticket.repair_ids.product_id, self.product | other, 'one repair order per selected product')
        self.assertEqual(ticket.repair_ids.ticket_id, ticket)
        repair = ticket.repair_ids[0]
        self.assertIn(category, repair.ms_repair_categ_ids)
        self.assertNotIn(other.categ_id, repair.ms_repair_categ_ids)
        repair.action_ms_start_repair()
        self.assertEqual(repair.state, 'under_repair')
        team.ms_auto_repair = False
        ticket = self.env['helpdesk.ticket'].create({'name': 'Question', 'description': 'Q', 'team_id': team.id})
        self.assertFalse(ticket.repair_ids)
        ticket = self.env['helpdesk.ticket'].create({'name': 'No team', 'description': 'Q'})
        self.assertEqual(len(ticket.repair_ids), 1)

    def test_crm_stage_gate(self):
        stage = self.env['crm.stage'].create({'name': 'Delivered gate', 'ms_requires_received': True,
                                              'ms_requires_survey': True})
        lead = self.env['crm.lead'].create({'name': 'Gate lead', 'partner_id': self.customer.id})
        with self.assertRaises(ValidationError):
            lead.stage_id = stage
        lead.ms_received = True
        with self.assertRaises(ValidationError):
            lead.stage_id = stage
        lead.ms_survey_file = 'dGVzdA=='
        lead.stage_id = stage
        self.assertEqual(lead.stage_id, stage)

    def test_webhook_creates_lead_with_channel_and_campaign(self):
        lead = self.env['crm.lead']._ms_create_from_message('whatsapp', {
            'phone': '01099999999', 'name': 'Ahmed', 'message': 'I need a quote', 'campaign': 'Winter 2026'})
        self.assertEqual(lead.ms_channel, 'whatsapp')
        self.assertEqual(lead.campaign_id.name, 'Winter 2026')
        self.assertEqual(lead.partner_id.phone, '01099999999')
        self.assertFalse(lead.user_id)

    def test_meta_events(self):
        Lead = self.env['crm.lead']
        messages = Lead._ms_parse_meta_event({'object': 'whatsapp_business_account', 'entry': [{'changes': [{'value': {
            'contacts': [{'wa_id': '201099999998', 'profile': {'name': 'Mona'}}],
            'messages': [{'from': '201099999998', 'type': 'text', 'text': {'body': 'Price?'},
                          'referral': {'headline': 'Sofa ad'}}]}}, {'value': {'statuses': [{'status': 'read'}]}}]}]})
        self.assertEqual(len(messages), 1)
        lead = Lead._ms_create_from_message(*messages[0])
        self.assertEqual((lead.ms_channel, lead.partner_id.name, lead.campaign_id.title), ('whatsapp', 'Mona', 'Sofa ad'))
        self.assertEqual(Lead._ms_create_from_message(*messages[0]), lead, 'same open conversation, same lead')
        messages = Lead._ms_parse_meta_event({'object': 'instagram', 'entry': [{'messaging': [
            {'sender': {'id': '555'}, 'message': {'text': 'Hello'}},
            {'sender': {'id': '1'}, 'message': {'text': 'our reply', 'is_echo': True}}]}]})
        self.assertEqual([m[0] for m in messages], ['meta'])
        self.assertEqual(Lead._ms_create_from_message(*messages[0]).partner_id.ms_meta_id, '555')

    def test_multi_order_payment_by_percent(self):
        first = self._order(1000)
        second = self._order(3000)
        wizard = self.env['ms.multi.payment.wizard'].create({
            'partner_id': self.customer.id, 'journal_id': self.bank_journal.id, 'amount': 2000,
            'allocation': 'percent',
            'line_ids': [(0, 0, {'order_id': first.id, 'percent': 50}),
                         (0, 0, {'order_id': second.id, 'percent': 50})]})
        wizard.action_pay()
        self.assertEqual(first.ms_open_amount, 0)
        self.assertEqual(second.ms_open_amount, 2000)
        self.assertEqual(first.so_payments, 1000)

    def test_multi_order_payment_as_accountant_before_invoicing(self):
        orders = self.env['sale.order']
        for amount in (1000, 500):
            orders |= orders.create({'partner_id': self.customer.id, 'order_line': [(0, 0, {
                'product_id': self.product.id, 'product_uom_qty': 1, 'price_unit': amount})]})
        user = new_test_user(self.env, 'ms_accountant', groups='account.group_account_user,sales_team.group_sale_salesman_all_leads')
        wizard = self.env['ms.multi.payment.wizard'].with_user(user).create({
            'partner_id': self.customer.id, 'journal_id': self.bank_journal.id, 'amount': 900,
            'line_ids': [(0, 0, {'order_id': orders[0].id, 'value': 600}),
                         (0, 0, {'order_id': orders[1].id, 'value': 300})]})
        wizard.action_pay()
        self.assertEqual(orders.mapped('ms_open_amount'), [400, 200])
        wizard.line_ids[0].value = 700
        wizard.amount = 1000
        with self.assertRaises(UserError):
            wizard.action_pay()

    def test_accountant_sees_own_branch_only(self):
        cairo, giza = self.env['ms.branch'].create([{'name': 'Cairo'}, {'name': 'Giza'}])
        order = self._order(1000)
        invoice = order.invoice_ids
        invoice.ms_branch_id = cairo
        user = new_test_user(self.env, 'ms_branch_user', groups='ms_custom_cash.group_ms_branch_accountant,sales_team.group_sale_salesman_all_leads')
        user.ms_branch_id = cairo
        moves = self.env['account.move'].with_user(user)
        self.assertTrue(moves.search([('id', '=', invoice.id)]))
        user.ms_branch_id = giza
        self.assertFalse(moves.search([('id', '=', invoice.id)]))
        self.assertFalse(self.env['account.move.line'].with_user(user).search([('move_id', '=', invoice.id)]))
        self.env.invalidate_all()
        self.assertEqual(order.with_user(user).ms_open_amount, 1000, 'sales stay visible for all branches')

    def test_order_addresses_and_invoice_dates(self):
        delivery = self.env['res.partner'].create({
            'name': 'Villa', 'type': 'delivery', 'parent_id': self.customer.id, 'street': '5 Nile St'})
        order = self._order(1000)
        self.assertEqual(delivery.with_context(ms_address_only=True).display_name, 'Villa, 5 Nile St')
        form = Form(self.env['sale.order'])
        form.partner_id = self.customer
        self.assertEqual(form.partner_shipping_id, delivery)
        order.write({'ms_second_payment_date': '2026-12-30', 'ms_last_payment_date': '2027-01-30'})
        self.assertEqual(str(order._prepare_invoice()['ms_last_payment_date']), '2027-01-30')

    def test_multi_order_payment_must_add_up(self):
        first = self._order(1000)
        wizard = self.env['ms.multi.payment.wizard'].create({
            'partner_id': self.customer.id, 'journal_id': self.bank_journal.id, 'amount': 900,
            'allocation': 'value', 'line_ids': [(0, 0, {'order_id': first.id, 'value': 500})]})
        with self.assertRaises(UserError):
            wizard.action_pay()

    def test_bank_statement_matching_clears_outstanding(self):
        import base64
        payment = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': self.customer.id,
            'amount': 500, 'journal_id': self.bank_journal.id, 'date': '2026-12-05', 'memo': 'REF-BANK-500'})
        payment.action_post()
        vendor = self.env['account.payment'].create({
            'payment_type': 'outbound', 'partner_type': 'supplier', 'partner_id': self.customer.id,
            'amount': 500, 'journal_id': self.bank_journal.id, 'date': '2026-12-05', 'memo': 'VENDOR'})
        vendor.action_post()
        csv_text = 'date,reference,amount\n06/12/2026,REF-BANK-500,500\n2026-12-06,,-500\n2026-12-06,UNKNOWN,777\n'
        wizard = self.env['ms.bank.match.wizard'].create({
            'journal_id': self.bank_journal.id, 'file': base64.b64encode(csv_text.encode()).decode(),
            'filename': 'statement.csv'})
        wizard.action_match()
        self.assertIn('Matched: 2', wizard.result)
        self.assertIn('Not matched: 1', wizard.result)
        bank_balance = sum(self.env['account.move.line'].search([
            ('account_id', '=', self.bank_account.id), ('parent_state', '=', 'posted')]).mapped('balance'))
        self.assertEqual(bank_balance, 0)
        self.assertEqual((payment | vendor).mapped('state'), ['paid', 'paid'])
        outstanding_open = payment.move_id.line_ids.filtered(
            lambda l: l.account_id == self.outstanding and not l.reconciled)
        self.assertFalse(outstanding_open)


@tagged('post_install', '-at_install')
class TestMsCustomCashRules(TransactionCase):

    def test_block_credit_sale_for_bounced_customer(self):
        company = self.env.company
        company.ms_cheque_block_credit_bounced = True
        partner = self.env['res.partner'].create({'name': 'Bounced Customer'})
        product = self.env['product.product'].create({'name': 'Credit item', 'list_price': 50, 'type': 'consu'})
        order = self.env['sale.order'].create({'partner_id': partner.id, 'order_line': [(0, 0, {
            'product_id': product.id, 'name': 'Credit item', 'product_uom_qty': 1, 'price_unit': 50})]})
        self.assertEqual(partner.ms_open_bounced_count, 0)
        order.action_confirm()
        self.assertEqual(order.state, 'sale')


@tagged('post_install', '-at_install')
class TestMsCustomCashStageVisibility(TransactionCase):

    def test_gated_stage_hidden_until_a_lead_is_received(self):
        stage = self.env['crm.stage'].create({'name': 'Gated column', 'ms_requires_received': True})
        self.env['crm.lead'].search([]).ms_received = False
        self.env['crm.lead'].create({'name': 'Not received yet'})
        no_stage = self.env['crm.stage']
        hidden = self.env['crm.lead']._read_group_stage_ids(no_stage, [('name', '=', 'Not received yet')])
        self.assertNotIn(stage.id, hidden.ids)
        self.env['crm.lead'].create({'name': 'Received lead', 'ms_received': True})
        shown = self.env['crm.lead']._read_group_stage_ids(no_stage, [('name', '=', 'Received lead')])
        self.assertIn(stage.id, shown.ids)
