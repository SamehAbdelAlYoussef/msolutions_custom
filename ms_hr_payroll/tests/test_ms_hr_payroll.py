from datetime import date

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'ms_hr_payroll')
class TestMsHrPayroll(TransactionCase):

    def _payslip(self, emp, day_from, day_to):
        version = self.env['hr.version'].search([('employee_id', '=', emp.id)], limit=1)
        version.write({'wage': emp.ms_basic_wage, 'contract_date_start': date(2026, 1, 1)})
        return self.env['hr.payslip'].create({
            'employee_id': emp.id, 'date_from': day_from, 'date_to': day_to,
            'contract_id': version.id, 'struct_id': self.env.ref('ms_hr_payroll.ms_hr_struct_regular').id,
        }), version

    def _line(self, slip, code):
        return slip.line_ids.filtered(lambda l: l.code == code)[:1].total

    def test_net_with_sanction_deduction(self):
        emp = self.env['hr.employee'].create({'name': 'Payroll Test', 'ms_basic_wage': 6000.0})
        viol = self.env['ms.hr.violation'].create({
            'employee_id': emp.id, 'date': date(2027, 2, 10), 'investigation_done': True,
            'type_id': self.env.ref('ms_hr_minicash.vtype_j2').id})
        viol.action_confirm()  # J2 first time = 1 day of basic wage (200)
        slip, _ = self._payslip(emp, date(2027, 2, 1), date(2027, 2, 28))
        slip.compute_sheet()
        self.assertAlmostEqual(self._line(slip, 'BASIC'), 6000.0)
        self.assertAlmostEqual(self._line(slip, 'MS_SANC'), -200.0)
        self.assertAlmostEqual(self._line(slip, 'NET'), 5800.0)

    def test_no_deduction_no_overtime(self):
        emp = self.env['hr.employee'].create({'name': 'Payroll Clean', 'ms_basic_wage': 3000.0})
        slip, _ = self._payslip(emp, date(2027, 3, 1), date(2027, 3, 31))
        slip.compute_sheet()
        self.assertAlmostEqual(self._line(slip, 'NET'), 3000.0)

    def test_payroll_cycle_dates(self):
        company = self.env.company
        company.ms_payroll_closing_day = '25'
        self.assertEqual(company._ms_current_cycle_dates(date(2026, 1, 10)),
                         (date(2025, 12, 26), date(2026, 1, 25)))
        self.assertEqual(company._ms_current_cycle_dates(date(2026, 1, 26)),
                         (date(2026, 1, 26), date(2026, 2, 25)))
        self.assertEqual(company._ms_current_cycle_dates(date(2026, 1, 25)),
                         (date(2025, 12, 26), date(2026, 1, 25)))
        company.ms_payroll_closing_day = '31'
        self.assertEqual(company._ms_current_cycle_dates(date(2026, 2, 10)),
                         (date(2026, 2, 1), date(2026, 2, 28)))
        company.ms_payroll_closing_day = '5'
        self.assertEqual(company._ms_current_cycle_dates(date(2026, 1, 10)),
                         (date(2026, 1, 6), date(2026, 2, 5)))

        company.ms_payroll_closing_day = '25'
        expected = company._ms_current_cycle_dates()
        defaults = self.env['hr.payslip'].default_get(['date_from', 'date_to'])
        self.assertEqual((defaults['date_from'], defaults['date_to']), expected)
        run_defaults = self.env['hr.payslip.run'].default_get(['date_start', 'date_end'])
        self.assertEqual((run_defaults['date_start'], run_defaults['date_end']), expected)
        emp = self.env['hr.employee'].create({'name': 'Cycle Test', 'ms_basic_wage': 3000.0})
        slip, _ = self._payslip(emp, *(self.env.company._ms_current_cycle_dates()))
        slip.compute_sheet()
        self.assertAlmostEqual(self._line(slip, 'NET'), 3000.0)

    def _company_employee(self, company, name, wage):
        emp = self.env['hr.employee'].create({
            'name': name, 'company_id': company.id, 'ms_basic_wage': wage})
        version = self.env['hr.version'].search([('employee_id', '=', emp.id)], limit=1)
        version.write({
            'wage': wage, 'contract_date_start': date(2026, 1, 1), 'contract_date_end': False,
            'struct_id': self.env.ref('ms_hr_payroll.ms_hr_struct_regular').id,
        })
        return emp

    def test_payrun_full_cycle(self):
        company = self.env['res.company'].create({'name': 'Payroll Run Test Co'})
        emp_a = self._company_employee(company, 'Run Emp A', 3000.0)
        emp_b = self._company_employee(company, 'Run Emp B', 6000.0)
        viol = self.env['ms.hr.violation'].create({
            'employee_id': emp_b.id, 'date': date(2027, 4, 10), 'investigation_done': True,
            'type_id': self.env.ref('ms_hr_minicash.vtype_j2').id})
        viol.action_confirm()  # 1 day of basic wage for emp_b = 200
        struct = self.env.ref('ms_hr_payroll.ms_hr_struct_regular')
        run = self.env['hr.payslip.run'].create({
            'name': 'Run 2027-04', 'date_start': date(2027, 4, 1), 'date_end': date(2027, 4, 30),
            'company_id': company.id, 'struct_id': struct.id})
        run.action_generate_payslips()
        self.assertEqual(len(run.slip_ids), 2)
        self.assertEqual(set(run.slip_ids.mapped('employee_id').ids), {emp_a.id, emp_b.id})
        self.assertTrue(all(s.state == 'verify' for s in run.slip_ids))
        self.assertAlmostEqual(run.total_gross, 9000.0)
        self.assertAlmostEqual(run.total_deductions, 200.0)
        self.assertAlmostEqual(run.total_net, 8800.0)
        self.assertEqual(run.payslip_count, 2)
        self.assertEqual(run.pending_count, 2)

        run.action_generate_payslips()  # no duplicates
        self.assertEqual(len(run.slip_ids), 2)

        with self.assertRaises(UserError):
            run.close_payslip_run()  # still waiting validation

        slip_b = run.slip_ids.filtered(lambda s: s.employee_id == emp_b)
        with self.assertRaises(UserError):
            slip_b.action_payslip_paid()  # not validated yet

        for s in run.slip_ids:
            s.action_payslip_done()
        self.assertEqual(run.pending_count, 0)
        run.close_payslip_run()
        self.assertEqual(run.state, 'close')
        with self.assertRaises(UserError):
            slip_b.action_payslip_done()  # batch is closed

        run.action_mark_paid()
        self.assertEqual(run.state, 'paid')
        self.assertTrue(all(run.slip_ids.mapped('paid')))
        self.assertTrue(all(run.slip_ids.mapped('paid_date')))
        with self.assertRaises(UserError):
            run.draft_payslip_run()
        with self.assertRaises(UserError):
            run.action_generate_payslips()

    def test_payrun_cancel_and_reset(self):
        company = self.env['res.company'].create({'name': 'Payroll Cancel Test Co'})
        self._company_employee(company, 'Cancel Emp', 4500.0)
        struct = self.env.ref('ms_hr_payroll.ms_hr_struct_regular')
        run = self.env['hr.payslip.run'].create({
            'name': 'Run Cancel', 'date_start': date(2027, 5, 1), 'date_end': date(2027, 5, 31),
            'company_id': company.id, 'struct_id': struct.id})
        run.action_generate_payslips()
        self.assertEqual(len(run.slip_ids), 1)
        run.action_cancel_run()
        self.assertEqual(run.state, 'cancel')
        with self.assertRaises(UserError):
            run.action_generate_payslips()
        run.draft_payslip_run()
        self.assertEqual(run.state, 'draft')
        run.action_compute_all()
        for s in run.slip_ids:
            s.action_payslip_done()
        run.slip_ids.action_payslip_paid()
        self.assertEqual(run.slip_ids.paid_date, fields.Date.context_today(run))
