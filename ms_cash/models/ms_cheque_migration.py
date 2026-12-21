import base64
import csv
import io
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class MsChequeMigrationWizard(models.TransientModel):
    """Load cheques still open at go-live. CSV columns: type,partner,amount,number,issue_date,due_date,state,journal_code.
    type: in|out. state: in_safe, under_collection (received) / delivered (issued).
    The opening entry is posted against an Opening equity account (Current Year Earnings)."""
    _name = 'ms.cheque.migration.wizard'
    _description = 'Opening cheques migration'

    file = fields.Binary(string='CSV file', required=True)
    result = fields.Text(readonly=True)

    def action_import(self):
        self.ensure_one()
        raw = base64.b64decode(self.file).decode('utf-8-sig', errors='replace')
        reader = csv.DictReader(io.StringIO(raw))
        cols = {f.strip().lower() for f in (reader.fieldnames or [])}
        required = {'type', 'partner', 'amount', 'number', 'issue_date', 'due_date', 'state', 'journal_code'}
        if not required <= cols:
            raise UserError(_('The CSV needs the columns: %s', ', '.join(sorted(required))))
        equity = self.env['account.account'].search(
            [('account_type', '=', 'equity_unaffected'), ('company_ids', 'in', self.env.company.id)], limit=1)
        if not equity:
            raise UserError(_('No "Current Year Earnings" account found for the opening entries.'))
        created, errors = 0, []
        for line_no, row in enumerate(reader, start=2):
            row = {k.strip().lower(): (v or '').strip() for k, v in row.items() if k}
            try:
                created += self._ms_migrate_row(row, equity)
            except Exception as exc:  # report the row, keep importing the rest
                errors.append('line %s: %s' % (line_no, exc))
        self.result = '\n'.join([_('Imported: %s', created)] + errors)
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new'}

    def _ms_migrate_row(self, row, equity):
        cheque_type = row['type']
        journal = self.env['account.journal'].search([('code', '=', row['journal_code']), ('type', '=', 'bank'),
                                                      ('company_id', '=', self.env.company.id)], limit=1)
        partner = self.env['res.partner'].search([('name', '=', row['partner'])], limit=1)
        if not journal or not partner:
            raise UserError(_('unknown journal %(j)s or partner %(p)s', j=row['journal_code'], p=row['partner']))
        cheque = self.env['ms.cheque'].create({
            'cheque_type': cheque_type, 'journal_id': journal.id, 'partner_id': partner.id,
            'amount': float(row['amount']), 'cheque_number': row['number'],
            'issue_date': row['issue_date'], 'received_date': row['issue_date'], 'due_date': row['due_date'],
            'memo': _('Opening balance migration'),
        })
        state = row['state']
        if cheque_type == 'in':
            if state == 'in_safe':
                lines = [(cheque._ms_company_account('ms_acc_notes_receivable_id'), False, cheque.amount, 0),
                         (equity, False, 0, cheque.amount)]
            elif state == 'under_collection':
                lines = [(cheque._ms_company_account('ms_acc_under_collection_id'), False, cheque.amount, 0),
                         (equity, False, 0, cheque.amount)]
            else:
                raise UserError(_('received cheques can only be in_safe or under_collection'))
        else:
            if state == 'delivered':
                lines = [(equity, False, cheque.amount, 0),
                         (cheque._ms_company_account('ms_acc_notes_payable_id'), False, 0, cheque.amount)]
            else:
                raise UserError(_('issued cheques can only be delivered'))
        cheque._ms_post(_('Opening balance'), lines, cheque.issue_date)
        cheque.with_context(ms_cheque_system=True).write({'state': state, 'name': cheque.name})
        if cheque_type == 'in' and state == 'under_collection':
            cheque.deposit_date = cheque.issue_date
        return 1
