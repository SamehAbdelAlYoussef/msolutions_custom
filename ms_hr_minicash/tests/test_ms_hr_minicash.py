from datetime import date, datetime, timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'ms_hr_minicash')
class TestMsCustomHr(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin_cal = cls.env.ref('ms_hr_minicash.cal_minicash_admin')
        cls.show2_cal = cls.env.ref('ms_hr_minicash.cal_minicash_show_2')
        cls.emp = cls.env['hr.employee'].create({
            'name': 'Test Employee', 'resource_calendar_id': cls.admin_cal.id, 'ms_basic_wage': 6000.0})
        cls.emp2 = cls.env['hr.employee'].create({
            'name': 'Test Employee 2', 'resource_calendar_id': cls.admin_cal.id, 'ms_basic_wage': 6000.0})

    # ---------- helpers: Cairo is UTC+2 in January ----------
    def _att(self, employee, day, start_h, end_h, start_m=0, end_m=0):
        local_in = datetime.combine(day, datetime.min.time()).replace(hour=start_h, minute=start_m)
        local_out = datetime.combine(day, datetime.min.time()).replace(hour=end_h, minute=end_m)
        return self.env['hr.attendance'].create({
            'employee_id': employee.id,
            'check_in': local_in - timedelta(hours=2),
            'check_out': local_out - timedelta(hours=2),
        })

    # ---------- wages ----------
    def test_wages(self):
        self.assertAlmostEqual(self.emp.ms_daily_wage, 200.0)
        self.assertAlmostEqual(self.emp.ms_hourly_wage, 25.0)

    # ---------- attendance: overtime, lateness, rest day, holiday ----------
    def test_overtime_day_and_late(self):
        att = self._att(self.emp, date(2027, 1, 4), 9, 20, start_m=50)  # Monday, 50 min late, 2h OT
        self.assertEqual(att.ms_day_type, 'normal')
        self.assertAlmostEqual(att.ms_late_minutes, 50.0)
        self.assertAlmostEqual(att.ms_ot_day_hours, 2.0)
        self.assertAlmostEqual(att.ms_ot_night_hours, 0.0)
        self.assertAlmostEqual(att.ms_ot_amount, 2 * 1.35 * 25.0)

    def test_overtime_crosses_night(self):
        att = self._att(self.emp, date(2027, 1, 4), 9, 23)  # OT 18:00-23:00 = 3h day + 2h night
        self.assertAlmostEqual(att.ms_ot_day_hours, 3.0)
        self.assertAlmostEqual(att.ms_ot_night_hours, 2.0)
        self.assertAlmostEqual(att.ms_ot_amount, (3 * 1.35 + 2 * 1.70) * 25.0)

    def test_no_overtime_on_time(self):
        att = self._att(self.emp, date(2027, 1, 4), 9, 18)
        self.assertAlmostEqual(att.ms_ot_amount, 0.0)
        self.assertAlmostEqual(att.ms_late_minutes, 0.0)

    def test_weekly_rest_day_friday(self):
        att = self._att(self.emp, date(2027, 1, 8), 9, 13)  # Friday = admin rest day
        self.assertEqual(att.ms_day_type, 'rest')
        self.assertAlmostEqual(att.ms_ot_amount, 2.0 * 200.0)

    def test_official_holiday(self):
        att = self._att(self.emp, date(2027, 1, 25), 9, 15)  # 25 Jan holiday
        self.assertEqual(att.ms_day_type, 'holiday')
        self.assertAlmostEqual(att.ms_ot_amount, 3.0 * 200.0)

    # ---------- sanctions ----------
    def _viol(self, code, employee=None, day=date(2027, 1, 10), investigated=True, **kw):
        vals = {'employee_id': (employee or self.emp).id,
                'type_id': self.env.ref('ms_hr_minicash.vtype_%s' % code.lower()).id,
                'date': day, 'investigation_done': investigated}
        vals.update(kw)
        return self.env['ms.hr.violation'].create(vals)

    def test_warning_then_deduction_ladder(self):
        v1 = self._viol('W1', day=date(2027, 1, 10), investigated=False)
        v1.action_confirm()  # first time = written warning, no investigation needed
        self.assertEqual(v1.applied_days, 0.0)
        self.assertTrue(v1.applied_penalty)
        v2 = self._viol('W1', day=date(2027, 1, 20), investigated=False)
        self.assertEqual(v2.occurrence, 2)
        with self.assertRaises(ValidationError):  # 2nd time is a deduction -> needs investigation
            v2.action_confirm()
        v2.investigation_done = True
        v2.action_confirm()
        self.assertAlmostEqual(v2.applied_days, 0.25)
        self.assertAlmostEqual(v2.applied_amount, 0.25 * 200.0)

    def test_outside_six_months_restarts_count(self):
        v1 = self._viol('W1', day=date(2027, 1, 10), investigated=False)
        v1.action_confirm()
        v2 = self._viol('W1', day=date(2027, 8, 10), investigated=False)
        self.assertEqual(v2.occurrence, 1)  # more than 6 months later = first offence again

    def test_monthly_cap_five_days(self):
        # 2 + 1 + 1 + 1 = 5 days ok; a further 0.5 day in the same month is blocked
        self._viol('J3', day=date(2027, 2, 2)).action_confirm()   # level 1 = 2 days
        self._viol('J2', day=date(2027, 2, 3)).action_confirm()   # level 1 = 1 day
        self._viol('J4', day=date(2027, 2, 4)).action_confirm()   # 1 day
        self._viol('J5', day=date(2027, 2, 5)).action_confirm()   # 1 day -> total 5
        with self.assertRaises(ValidationError):
            self._viol('J1', day=date(2027, 2, 6)).action_confirm()  # +0.5 -> over 5

    def test_cap_is_per_month(self):
        self._viol('J3', day=date(2027, 3, 2)).action_confirm()
        self._viol('J2', day=date(2027, 3, 3)).action_confirm()
        self._viol('J4', day=date(2027, 3, 4)).action_confirm()
        self._viol('J5', day=date(2027, 3, 5)).action_confirm()
        self._viol('J1', day=date(2027, 4, 6)).action_confirm()  # new month, allowed

    def test_investigation_within_30_days(self):
        v = self._viol('W2', day=date(2027, 5, 10), investigated=True,
                       investigation_date=date(2027, 4, 1))  # 39 days later
        with self.assertRaises(ValidationError):
            v.action_confirm()

    def test_fourth_repeat_doubles(self):
        # E10 level 1..4 = 0.5, 1, 2, 3 days. Five times in six months -> 5th doubled (2 x 3 = 6 days)
        days = [date(2027, 1, 10), date(2027, 2, 10), date(2027, 3, 10), date(2027, 4, 10)]
        for d in days:
            self._viol('E10', day=d, employee=self.emp2).action_confirm()
        v5 = self._viol('E10', day=date(2027, 5, 10), employee=self.emp2)
        self.assertEqual(v5.occurrence, 5)
        self.assertTrue(v5.needs_hr_decision)
        self.assertAlmostEqual(v5.preview_days, 6.0)

    def test_unreadable_levels_flagged(self):
        blocked = self.env['ms.hr.violation.level'].search([('needs_review', '=', True)])
        self.assertTrue(blocked)  # dark cells in the source list are flagged for HR

    # ---------- leave ----------
    def test_annual_leave_notice_48h(self):
        alloc = self.env['hr.leave.allocation'].create({
            'name': 'test alloc', 'employee_id': self.emp.id,
            'holiday_status_id': self.env.ref('ms_hr_minicash.leave_type_annual_regular').id,
            'number_of_days': 15, 'allocation_type': 'regular'})
        alloc.action_approve()
        today = fields.Date.context_today(self.emp)
        with self.assertRaises(ValidationError):
            self.env['hr.leave'].create({
                'employee_id': self.emp.id,
                'holiday_status_id': self.env.ref('ms_hr_minicash.leave_type_annual_regular').id,
                'request_date_from': today + timedelta(days=1), 'request_date_to': today + timedelta(days=1)})
        leave = self.env['hr.leave'].create({
            'employee_id': self.emp.id,
            'holiday_status_id': self.env.ref('ms_hr_minicash.leave_type_annual_regular').id,
            'request_date_from': today + timedelta(days=5), 'request_date_to': today + timedelta(days=5)})
        self.assertTrue(leave.id)
