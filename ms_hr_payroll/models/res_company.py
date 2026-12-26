import calendar
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    ms_payroll_closing_day = fields.Selection(
        selection='_selection_ms_payroll_closing_day',
        string='Payroll cycle closing day',
        default='31',
        required=True,
        help='Last day of the monthly payroll cycle. The cycle starts the day after the previous closing day and ends on the closing day.')

    @api.model
    def _selection_ms_payroll_closing_day(self):
        sel = [(str(d), _('%d of the pay month') % d) for d in range(22, 31)]
        sel.append(('31', _('Last day of the pay month')))
        sel += [(str(d), _('%d of the next month') % d) for d in range(1, 10)]
        return sel

    def _ms_closing_on(self, year, month):
        self.ensure_one()
        day = int(self.ms_payroll_closing_day or 31)
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, min(day, last_day))

    def _ms_current_cycle_dates(self, ref_date=None):
        """(start, end) of the open salary cycle for ref_date (default: today).

        Closing day 25: 2026-01-10 -> (2025-12-26, 2026-01-25).
        Closing day 5 (next month): 2026-01-10 -> (2026-01-06, 2026-02-05).
        Closing day 31 (last day): 2026-01-10 -> (2026-01-01, 2026-01-31).
        """
        self.ensure_one()
        ref = fields.Date.context_today(self) if ref_date is None else fields.Date.to_date(ref_date)
        closing = self._ms_closing_on(ref.year, ref.month)
        if closing < ref:
            nxt = ref + relativedelta(months=1)
            closing = self._ms_closing_on(nxt.year, nxt.month)
        prev_month_last = closing.replace(day=1) - timedelta(days=1)
        prev_closing = self._ms_closing_on(prev_month_last.year, prev_month_last.month)
        return prev_closing + timedelta(days=1), closing
