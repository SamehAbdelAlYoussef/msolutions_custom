from odoo import api, SUPERUSER_ID

CHEQUE_ACCOUNTS = [
    ('ms_acc_notes_receivable_id', 'Notes Receivable (Cheques)', 'MSCHQ.NR', 'asset_current'),
    ('ms_acc_under_collection_id', 'Cheques Under Collection', 'MSCHQ.UC', 'asset_current'),
    ('ms_acc_notes_payable_id', 'Notes Payable (Cheques)', 'MSCHQ.NP', 'liability_current'),
    ('ms_acc_bank_charges_id', 'Bank Charges (Cheques)', 'MSCHQ.FEE', 'expense'),
]


def ensure_cheque_accounts(company):
    """Create the four intermediary cheque accounts for one company when they are not set yet."""
    env = company.env
    for field, name, code, acc_type in CHEQUE_ACCOUNTS:
        if company[field]:
            continue
        account = env['account.account'].with_company(company).search(
            [('code', '=', code), ('company_ids', 'in', company.id)], limit=1)
        if not account:
            account = env['account.account'].with_company(company).create({
                'name': name,
                'code': code,
                'account_type': acc_type,
                'company_ids': [(4, company.id)],
            })
        company[field] = account.id


def post_init_hook(env):
    for company in env['res.company'].search([]):
        ensure_cheque_accounts(company)
    # The administrator sees and manages cheques straight after install.
    admin = env.ref('base.user_admin', raise_if_not_found=False)
    manager = env.ref('ms_cash.group_ms_cash_manager', raise_if_not_found=False)
    if admin and manager:
        admin.write({'group_ids': [(4, manager.id)]})
