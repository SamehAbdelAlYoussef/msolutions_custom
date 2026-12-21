from datetime import timedelta

from odoo import api, fields, models, _


def _business_days_between(start, end):
    """Business days (Sunday to Thursday, Friday and Saturday are the weekend) from start to end."""
    count, day = 0, start
    while day < end:
        day += timedelta(days=1)
        if day.weekday() not in (4, 5):
            count += 1
    return count


class MsChequeAlerts(models.Model):
    _inherit = 'ms.cheque'

    @api.model
    def _cron_ms_cheque_alerts(self):
        """Daily: due-date alerts, late collections, low cheque books, payable cash shortfall, aging refresh."""
        today = fields.Date.context_today(self)
        self._cron_refresh_aging()
        for company in self.env['res.company'].search([]):
            cheques = self.with_company(company).search([('company_id', '=', company.id)])
            # Received cheques due soon and still in the safe: deposit them.
            for cheque in cheques.filtered(lambda c: c.cheque_type == 'in' and c.state == 'in_safe'
                                           and c.due_date <= today + timedelta(days=company.ms_cheque_due_alert_days)):
                label = _('Due today, not deposited') if cheque.due_date == today else _('Due soon, deposit it')
                cheque._ms_alert(label, cheque.user_id)
            # Deposited, not collected for too many business days.
            for cheque in cheques.filtered(lambda c: c.cheque_type == 'in' and c.state == 'under_collection'
                                           and c.deposit_date):
                if _business_days_between(cheque.deposit_date, today) > company.ms_cheque_collection_max_days:
                    cheque._ms_alert(_('Under collection too long: check with the bank'),
                                     self._ms_group_users('ms_cash.group_ms_cash_accountant')[:1])
            # Open bounced receivable: notify the finance manager.
            for cheque in cheques.filtered(lambda c: c.cheque_type == 'in' and c.state == 'bounced'):
                cheque._ms_alert(_('Bounced cheque open'), self._ms_group_users('ms_cash.group_ms_cash_manager')[:1])
            # Issued payables due within the alert window.
            due_out = cheques.filtered(lambda c: c.cheque_type == 'out' and c.state == 'delivered'
                                       and c.due_date <= today + timedelta(days=company.ms_cheque_payable_alert_days))
            for cheque in due_out:
                cheque._ms_alert(_('Payable cheque due soon: keep bank cover'),
                                 self._ms_group_users('ms_cash.group_ms_cash_manager')[:1])
            # Expected shortfall: payable cheques due in the window vs current bank balance.
            journals = self.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', company.id)])
            for journal in journals:
                due_amount = sum(due_out.filtered(lambda c: c.journal_id == journal).mapped('amount'))
                balance = self._ms_bank_balance(journal)
                if due_amount and due_amount > balance:
                    manager_users = self._ms_group_users('ms_cash.group_ms_cash_manager')[:1]
                    for cheque in due_out.filtered(lambda c: c.journal_id == journal)[:1]:
                        cheque._ms_alert(_('Expected shortfall: payable cheques %(due)s exceed bank balance %(bal)s',
                                           due=due_amount, bal=balance), manager_users)
            # Cheque books running low.
            for book in self.env['ms.cheque.book'].with_company(company).search(
                    [('company_id', '=', company.id), ('state', '=', 'active')]):
                if book.remaining <= company.ms_cheque_book_low_threshold:
                    book.activity_schedule('mail.mail_activity_data_todo', date_deadline=today,
                                           summary=_('Cheque book running low: %s left', book.remaining),
                                           user_id=self._ms_group_users('ms_cash.group_ms_cash_accountant')[:1].id or self.env.uid)
        return True

    @api.model
    def _ms_group_users(self, xmlid):
        # all_user_ids includes users who get the group through a higher one (a Finance Manager is also an Accountant).
        return self.env.ref(xmlid).all_user_ids.filtered(lambda u: u.active and not u.share)

    def _ms_bank_balance(self, journal):
        account = journal.default_account_id
        if not account:
            return 0.0
        lines = self.env['account.move.line'].search([
            ('account_id', '=', account.id), ('parent_state', '=', 'posted'),
            ('company_id', '=', journal.company_id.id)])
        return sum(lines.mapped('balance'))

    def _ms_alert(self, summary, users):
        """One open to-do per cheque and summary, so the daily job never duplicates it."""
        today = fields.Date.context_today(self)
        for user in users:
            exists = self.env['mail.activity'].search_count([
                ('res_model', '=', self._name), ('res_id', '=', self.id),
                ('summary', '=', summary), ('user_id', '=', user.id)])
            if not exists:
                self.activity_schedule('mail.mail_activity_data_todo', date_deadline=today,
                                       summary=summary, user_id=user.id)
                if user.partner_id.email:
                    self.message_post(body=summary, partner_ids=[user.partner_id.id],
                                      subtype_xmlid='mail.mt_note')
