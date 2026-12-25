import base64
import csv
import io
from datetime import date, datetime

from odoo import fields, models, _
from odoo.exceptions import UserError


class MsBankMatchWizard(models.TransientModel):
    """Import a bank statement (CSV or Excel: date, reference, amount) and clear the matching customer and vendor
    payments that sit on the outstanding account. Money in is positive, money out is negative."""
    _name = 'ms.bank.match.wizard'
    _description = 'Bank statement matching'

    journal_id = fields.Many2one('account.journal', required=True, domain="[('type', '=', 'bank')]")
    file = fields.Binary(string='Bank statement (CSV or Excel)', required=True)
    filename = fields.Char()
    result = fields.Text(readonly=True)

    def _ms_table(self):
        raw = base64.b64decode(self.file)
        if raw[:2] == b'PK':
            import openpyxl  # noqa: PLC0415
            sheet = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True).worksheets[0]
            return [list(row) for row in sheet.iter_rows(values_only=True)]
        return list(csv.reader(io.StringIO(raw.decode('utf-8-sig', errors='replace'))))

    def _ms_date(self, value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
            try:
                return datetime.strptime(str(value or '').strip(), fmt).date()
            except ValueError:
                continue
        raise UserError(_('Date "%s" is not readable. Use YYYY-MM-DD or DD/MM/YYYY.', value))

    def _ms_rows(self):
        table = self._ms_table()
        header = [str(cell or '').strip().lower() for cell in table[0]] if table else []
        if not {'date', 'reference', 'amount'} <= set(header):
            raise UserError(_('The file needs the columns: date, reference, amount.'))
        rows = []
        for cells in table[1:]:
            row = dict(zip(header, cells))
            if row.get('amount') in (None, ''):
                continue
            try:
                amount = float(str(row['amount']).replace(',', ''))
            except ValueError:
                raise UserError(_('Amount "%s" is not a number.', row['amount'])) from None
            rows.append((self._ms_date(row['date']), str(row['reference'] or '').strip(), amount))
        return rows

    def _ms_outstanding_line(self, payment):
        """The payment's line on the outstanding (in transit) account, i.e. not receivable/payable and not the bank."""
        bank_account = self.journal_id.default_account_id
        return payment.move_id.line_ids.filtered(
            lambda l: l.account_id != bank_account and l.account_id.reconcile
            and l.account_id.account_type not in ('asset_receivable', 'liability_payable')
            and not l.reconciled)[:1]

    def action_match(self):
        self.ensure_one()
        currency = self.journal_id.currency_id or self.journal_id.company_id.currency_id
        payments = self.env['account.payment'].search([
            ('journal_id', '=', self.journal_id.id), ('state', '=', 'in_process'),
            ('currency_id', '=', currency.id)]).filtered(self._ms_outstanding_line)
        matched, unmatched, waiting = [], [], []

        def clear(payment, row):
            nonlocal payments
            self._ms_clear(payment, row[2], row[0])
            payments -= payment
            matched.append('%s %s' % (payment.name, row[1]))

        # references first, so that a match by amount alone never takes the payment of another line
        for row in self._ms_rows():
            day, reference, amount = row
            candidates = self._ms_candidates(payments, currency, amount).filtered(
                lambda p: reference and (reference in (p.memo or '') or reference in (p.payment_reference or '')
                                         or reference == p.name))
            if len(candidates) == 1:
                clear(candidates, row)
            else:
                waiting.append(row)
        for row in waiting:
            candidates = self._ms_candidates(payments, currency, row[2])
            if len(candidates) == 1:
                clear(candidates, row)
            else:
                reason = _('several payments have this amount') if candidates else _('no payment found')
                unmatched.append('%s %s %s: %s' % (*row, reason))
        lines = [_('Matched: %d', len(matched))] + ['  ' + m for m in matched]
        lines += [_('Not matched: %d', len(unmatched))] + ['  ' + u for u in unmatched]
        self.result = '\n'.join(lines)
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new'}

    def _ms_candidates(self, payments, currency, amount):
        direction = 'inbound' if amount > 0 else 'outbound'
        return payments.filtered(
            lambda p: p.payment_type == direction and not currency.compare_amounts(p.amount, abs(amount)))

    def _ms_clear(self, payment, amount, day):
        """Bank side: Dr/Cr bank against the outstanding account, then reconcile with the payment's outstanding line."""
        outstanding = self._ms_outstanding_line(payment)
        balance = -outstanding.balance
        common = {'currency_id': outstanding.currency_id.id, 'partner_id': payment.partner_id.id}
        move = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.journal_id.id, 'date': day,
            'ref': _('Bank statement %s', payment.name), 'company_id': self.journal_id.company_id.id,
            'ms_branch_id': payment.ms_branch_id.id,
            'line_ids': [
                (0, 0, {**common, 'name': _('Bank'), 'account_id': self.journal_id.default_account_id.id,
                        'balance': -balance, 'amount_currency': outstanding.amount_currency}),
                (0, 0, {**common, 'name': _('Clear outstanding'), 'account_id': outstanding.account_id.id,
                        'balance': balance, 'amount_currency': -outstanding.amount_currency}),
            ]})
        move.action_post()
        clear_line = move.line_ids.filtered(lambda l: l.account_id == outstanding.account_id)
        (outstanding | clear_line).reconcile()
