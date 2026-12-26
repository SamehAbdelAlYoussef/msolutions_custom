from datetime import datetime, time

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    paid_date = fields.Date(string='Paid on', readonly=True, copy=False)

    @api.model
    def _ms_cycle_dates(self):
        return self.env.company._ms_current_cycle_dates()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'date_from' in fields_list or 'date_to' in fields_list:
            start, end = self._ms_cycle_dates()
            if 'date_from' in fields_list:
                res['date_from'] = start
            if 'date_to' in fields_list:
                res['date_to'] = end
        return res

    @api.model_create_multi
    def create(self, vals_list):
        start, end = self._ms_cycle_dates()
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            vals.setdefault('date_from', start)
            vals.setdefault('date_to', end)
            prepared.append(vals)
        return super().create(prepared)

    @api.model
    def _ms_period_amounts(self, employee, date_from, date_to):
        """Amounts that feed the MS inputs for one employee and one period."""
        company = employee.company_id or self.env.company
        daily = employee.ms_daily_wage
        start, end = datetime.combine(date_from, time.min), datetime.combine(date_to, time.max)

        attendances = self.env['hr.attendance'].search([
            ('employee_id', '=', employee.id), ('check_in', '>=', start), ('check_in', '<=', end)])
        overtime = sum(attendances.mapped('ms_ot_amount'))

        violations = self.env['ms.hr.violation'].search([
            ('employee_id', '=', employee.id), ('state', '=', 'confirmed'),
            ('date', '>=', date_from), ('date', '<=', date_to)])
        sanction_days = sum(violations.mapped('applied_days'))
        cap_days = company.ms_max_deduction_days or 5.0
        sanction = min(sanction_days, cap_days) * daily

        leaves = self.env['hr.leave'].search([
            ('employee_id', '=', employee.id), ('state', '=', 'validate'),
            ('holiday_status_id.unpaid', '=', True),
            ('request_date_from', '<=', date_to), ('request_date_to', '>=', date_from)])
        unpaid_days = sum(leaves.mapped('number_of_days'))
        return {'MS_OT': overtime, 'MS_SANC': sanction, 'MS_UNPAID': unpaid_days * daily}

    def _ms_sync_inputs(self):
        """Keep the MS_* payslip inputs in step with attendance, sanctions and unpaid leave."""
        codes = {
            'MS_OT': _('Overtime (from attendance)'),
            'MS_SANC': _('Sanctions deduction'),
            'MS_UNPAID': _('Unpaid leave deduction'),
        }
        for slip in self:
            if not slip.employee_id or not slip.date_from or not slip.date_to:
                continue
            amounts = self._ms_period_amounts(slip.employee_id, slip.date_from, slip.date_to)
            for code, label in codes.items():
                line = slip.input_line_ids.filtered(lambda l, c=code: l.code == c)[:1]
                vals = {'amount': amounts[code], 'name': label, 'contract_id': slip.contract_id.id}
                if line:
                    line.write(vals)
                else:
                    slip.input_line_ids.create(dict(vals, payslip_id=slip.id, code=code))

    def compute_sheet(self):
        self._ms_sync_inputs()
        return super().compute_sheet()

    def action_payslip_done(self):
        for slip in self:
            if slip.payslip_run_id and slip.payslip_run_id.state in ('close', 'paid', 'cancel'):
                raise UserError(_('This payslip belongs to a closed batch.'))
        return super().action_payslip_done()

    def action_payslip_paid(self):
        for slip in self:
            if slip.state != 'done':
                raise UserError(_('Only validated payslips can be marked as paid.'))
        return self.write({'paid': True, 'paid_date': fields.Date.context_today(self)})
