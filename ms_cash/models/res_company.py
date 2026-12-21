from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    ms_acc_notes_receivable_id = fields.Many2one(
        'account.account', string='Notes receivable (cheques)', check_company=True)
    ms_acc_under_collection_id = fields.Many2one(
        'account.account', string='Cheques under collection', check_company=True)
    ms_acc_notes_payable_id = fields.Many2one(
        'account.account', string='Notes payable (cheques)', check_company=True)
    ms_acc_bank_charges_id = fields.Many2one(
        'account.account', string='Bank charges (cheques)', check_company=True)
    ms_cheque_approval_limit = fields.Monetary(
        string='Accountant approval limit', currency_field='currency_id', default=0.0,
        help='Issued cheques above this amount need the Finance Manager to approve them.')
    ms_cheque_max_redeposit = fields.Integer(string='Max re-deposits of a bounced cheque', default=2)
    ms_cheque_book_low_threshold = fields.Integer(string='Alert when unused cheques left <=', default=5)
    ms_cheque_due_alert_days = fields.Integer(string='Receivable alert days before due', default=3)
    ms_cheque_payable_alert_days = fields.Integer(string='Payable alert days before due', default=7)
    ms_cheque_collection_max_days = fields.Integer(
        string='Business days under collection before alert', default=5)
    ms_cheque_old_receipt_months = fields.Integer(
        string='Warn when received cheque is older than (months)', default=6)
    ms_cheque_block_credit_bounced = fields.Boolean(
        string='Block confirming sales orders for customers with an open bounced cheque', default=False)
