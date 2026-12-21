from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'ms_cash')
class TestMsCash(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env.user.write({'group_ids': [(4, cls.env.ref('ms_cash.group_ms_cash_manager').id)]})
        if not cls.env['account.journal'].search([('type', '=', 'general'), ('company_id', '=', cls.company.id)], limit=1):
            cls.env['account.journal'].create({
                'name': 'Miscellaneous', 'code': 'MISC', 'type': 'general', 'company_id': cls.company.id})
        cls.bank_account = cls.env['account.account'].create({
            'name': 'Test bank', 'code': 'TSTBANK1', 'account_type': 'asset_cash',
            'company_ids': [(4, cls.company.id)]})
        cls.journal = cls.env['account.journal'].create({
            'name': 'Test Bank', 'code': 'TBK', 'type': 'bank',
            'default_account_id': cls.bank_account.id, 'company_id': cls.company.id})
        receivable = cls.env['account.account'].create({
            'name': 'Test receivable', 'code': 'TSTREC1', 'account_type': 'asset_receivable',
            'reconcile': True, 'company_ids': [(4, cls.company.id)]})
        payable = cls.env['account.account'].create({
            'name': 'Test payable', 'code': 'TSTPAY1', 'account_type': 'liability_payable',
            'reconcile': True, 'company_ids': [(4, cls.company.id)]})
        cls.customer = cls.env['res.partner'].create({'name': 'Test Customer'})
        cls.supplier = cls.env['res.partner'].create({'name': 'Test Supplier'})
        cls.customer.with_company(cls.company).property_account_receivable_id = receivable
        cls.supplier.with_company(cls.company).property_account_payable_id = payable
        cls.book = cls.env['ms.cheque.book'].create({
            'name': 'Book 1', 'journal_id': cls.journal.id, 'prefix': 'NBE-',
            'start_number': 100001, 'end_number': 100010, 'digits': 6})
        cls.book.action_activate()

    def _cheque(self, **vals):
        base = {'cheque_type': 'in', 'journal_id': self.journal.id, 'partner_id': self.customer.id,
                'amount': 25000, 'cheque_number': '555001', 'drawer_name': 'Test Customer',
                'issue_date': '2026-12-01', 'received_date': '2026-12-02', 'due_date': '2026-12-20'}
        base.update(vals)
        return self.env['ms.cheque'].create(base)

    def _moves_total(self, cheque, account):
        return sum(cheque.move_ids.line_ids.filtered(lambda l: l.account_id == account and l.parent_state == 'posted').mapped('balance'))

    def test_receivable_full_life(self):
        c = self._cheque()
        c.action_receive()
        self.assertEqual(c.state, 'in_safe')
        nr = self.company.ms_acc_notes_receivable_id
        self.assertEqual(self._moves_total(c, nr), 25000)
        deposit = self.env['ms.cheque.deposit'].create({'journal_id': self.journal.id, 'cheque_ids': [(6, 0, c.ids)]})
        deposit.action_deposit()
        self.assertEqual(c.state, 'under_collection')
        self.assertEqual(self._moves_total(c, nr), 0)
        c.action_collect()
        self.assertEqual(c.state, 'collected')
        self.assertEqual(self._moves_total(c, self.bank_account), 25000)
        self.assertEqual(self._moves_total(c, self.company.ms_acc_under_collection_id), 0)

    def test_bounce_redeposit_and_fees(self):
        c = self._cheque(cheque_number='555002')
        c.action_receive()
        self.env['ms.cheque.deposit'].create({'journal_id': self.journal.id, 'cheque_ids': [(6, 0, c.ids)]}).action_deposit()
        c._ms_bounce_in(c.received_date, 'Insufficient funds', 100)
        self.assertEqual(c.state, 'bounced')
        self.assertEqual(c.bounce_count, 1)
        uc = self.company.ms_acc_under_collection_id
        self.assertEqual(self._moves_total(c, uc), 0)
        c.action_redeposit()
        self.assertEqual(c.state, 'under_collection')
        self.assertEqual(self._moves_total(c, uc), 25000)

    def test_payable_numbering_and_entries(self):
        c = self.env['ms.cheque'].create({
            'cheque_type': 'out', 'journal_id': self.journal.id, 'partner_id': self.supplier.id,
            'amount': 5000, 'issue_date': '2026-12-01', 'received_date': '2026-12-03', 'due_date': '2026-12-30'})
        c.action_approve()
        c.action_issue()
        self.assertEqual(c.cheque_number, 'NBE-100001')
        self.assertEqual(c.state, 'issued')
        c.action_deliver()
        np_acc = self.company.ms_acc_notes_payable_id
        self.assertEqual(self._moves_total(c, np_acc), -5000)
        c.action_pay()
        self.assertEqual(self._moves_total(c, np_acc), 0)
        self.assertEqual(self._moves_total(c, self.bank_account), -5000)

    def test_refund_reverses_delivery(self):
        c = self.env['ms.cheque'].create({
            'cheque_type': 'out', 'journal_id': self.journal.id, 'partner_id': self.supplier.id,
            'amount': 700, 'issue_date': '2026-12-01', 'received_date': '2026-12-03', 'due_date': '2026-12-30'})
        c.action_approve()
        c.action_issue()
        c.action_deliver()
        c.action_refund()
        self.assertEqual(c.state, 'refunded')
        self.assertEqual(self._moves_total(c, self.company.ms_acc_notes_payable_id), 0)

    def test_cancel_issued_keeps_number_and_no_entry(self):
        c = self.env['ms.cheque'].create({
            'cheque_type': 'out', 'journal_id': self.journal.id, 'partner_id': self.supplier.id,
            'amount': 900, 'issue_date': '2026-12-01', 'received_date': '2026-12-03', 'due_date': '2026-12-30'})
        c.action_approve()
        c.action_issue()
        number = c.cheque_number
        c._ms_cancel('Typo in payee')
        self.assertEqual(c.state, 'cancelled')
        self.assertEqual(c.cheque_number, number)
        self.assertFalse(c.move_ids)

    def test_duplicate_received_number_blocked(self):
        self._cheque(cheque_number='777001')
        with self.assertRaises(ValidationError):
            self._cheque(cheque_number='777001')

    def test_due_before_issue_blocked(self):
        with self.assertRaises(ValidationError):
            self._cheque(issue_date='2026-12-10', due_date='2026-12-01', cheque_number='777002')

    def test_book_exhaustion_and_overlap(self):
        with self.assertRaises(ValidationError):
            self.env['ms.cheque.book'].create({
                'name': 'Book overlap', 'journal_id': self.journal.id, 'start_number': 100005, 'end_number': 100020})
        book = self.env['ms.cheque.book'].create({
            'name': 'Tiny', 'journal_id': self.env['account.journal'].create({
                'name': 'Tiny bank', 'code': 'TNY', 'type': 'bank',
                'default_account_id': self.bank_account.id, 'company_id': self.company.id}).id,
            'prefix': 'T-', 'start_number': 1, 'end_number': 1, 'digits': 2})
        book.action_activate()
        self.assertEqual(book._ms_take_number(), 'T-01')
        self.assertEqual(book.state, 'exhausted')
        with self.assertRaises(UserError):
            book._ms_take_number()

    def test_bounced_customer_flag(self):
        c = self._cheque(cheque_number='888001')
        c.action_receive()
        self.env['ms.cheque.deposit'].create({'journal_id': self.journal.id, 'cheque_ids': [(6, 0, c.ids)]}).action_deposit()
        c._ms_bounce_in(c.received_date, 'Test', 0)
        self.assertEqual(self.customer.ms_open_bounced_count, 1)

    def test_opening_migration_and_deposit_report(self):
        import base64
        self.journal.code = 'TBK'
        csv_text = ('type,partner,amount,number,issue_date,due_date,state,journal_code\n'
                    'in,Test Customer,1500,OPEN-1,2026-11-01,2026-12-30,in_safe,TBK\n'
                    'out,Test Supplier,800,OPEN-2,2026-11-01,2026-12-31,delivered,TBK\n')
        wizard = self.env['ms.cheque.migration.wizard'].create({'file': base64.b64encode(csv_text.encode())})
        wizard.action_import()
        self.assertRegex(wizard.result, r'\b2\b')  # message is translated; check the count only
        opened = self.env['ms.cheque'].search([('cheque_number', '=', 'OPEN-1')])
        self.assertEqual(opened.state, 'in_safe')
        self.assertEqual(self._moves_total(opened, self.company.ms_acc_notes_receivable_id), 1500)
        slip = self.env['ms.cheque.deposit'].create({'journal_id': self.journal.id, 'cheque_ids': [(6, 0, opened.ids)]})
        slip.action_deposit()
        pdf, _ = self.env['ir.actions.report']._render_qweb_pdf('ms_cash.action_report_ms_deposit_slip', slip.ids)
        self.assertTrue(pdf)

    def test_aging_report_renders(self):
        c = self._cheque(cheque_number='AGE-1')
        c.action_receive()
        pdf, _ = self.env['ir.actions.report']._render_qweb_pdf('ms_cash.action_report_ms_cheque_aging', c.ids)
        self.assertTrue(pdf)

    def test_cancel_deposited_slip_returns_to_safe(self):
        c = self._cheque(cheque_number='DEP-CANCEL-1')
        c.action_receive()
        slip = self.env['ms.cheque.deposit'].create({'journal_id': self.journal.id, 'cheque_ids': [(6, 0, c.ids)]})
        slip.action_deposit()
        slip.action_cancel()
        self.assertEqual(slip.state, 'cancelled')
        self.assertEqual(c.state, 'in_safe')
        self.assertFalse(c.deposit_id)
        self.assertEqual(self._moves_total(c, self.company.ms_acc_notes_receivable_id), 25000)
        self.assertEqual(self._moves_total(c, self.company.ms_acc_under_collection_id), 0)

    def test_zero_amount_blocked(self):
        from psycopg2 import IntegrityError
        from odoo.tools import mute_logger
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self._cheque(cheque_number='ZERO-1', amount=0)

    def test_alert_recipients_resolve(self):
        manager = self.env['res.users'].create({
            'name': 'Cheque Manager', 'login': 'ms_cash_test_manager',
            'group_ids': [(4, self.env.ref('ms_cash.group_ms_cash_manager').id)]})
        # A Finance Manager also receives the Accountant alerts (implied group).
        self.assertIn(manager, self.env['ms.cheque']._ms_group_users('ms_cash.group_ms_cash_accountant'))
        self.assertIn(manager, self.env['ms.cheque']._ms_group_users('ms_cash.group_ms_cash_manager'))

    def test_draft_cheque_has_aging_and_accountant_can_migrate(self):
        c = self._cheque(cheque_number='AGE-DRAFT', due_date='2026-12-20')
        self.assertTrue(c.age_bucket)  # set on save, not only by the daily job
        accountant = self.env['res.users'].create({
            'name': 'Cheque Accountant', 'login': 'ms_cash_test_accountant',
            'group_ids': [(4, self.env.ref('ms_cash.group_ms_cash_accountant').id)]})
        self.assertTrue(self.env['ms.cheque.migration.wizard'].with_user(accountant).has_access('create'))
