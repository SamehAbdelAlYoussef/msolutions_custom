from datetime import datetime, time, timedelta

import pytz
from odoo import api, fields, models


def _overlap_hours(a_start, a_end, b_start, b_end):
    start, end = max(a_start, b_start), min(a_end, b_end)
    return max(0.0, (end - start).total_seconds() / 3600.0)


def _hour_to_time(h):
    return time(int(h) % 24, int(round((h - int(h)) * 60)) % 60)


def _day_at(day, hour_float):
    return datetime.combine(day, time(0)) + timedelta(hours=hour_float)


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    ms_day_type = fields.Selection([
        ('normal', 'Working day'), ('rest', 'Weekly rest day'), ('holiday', 'Official holiday'),
    ], string='Day type', compute='_compute_ms_overtime', store=True)
    ms_late_minutes = fields.Float(string='Late minutes', compute='_compute_ms_overtime', store=True, digits=(16, 0))
    ms_ot_day_hours = fields.Float(string='Day overtime hours', compute='_compute_ms_overtime', store=True, digits=(16, 2))
    ms_ot_night_hours = fields.Float(string='Night overtime hours', compute='_compute_ms_overtime', store=True, digits=(16, 2))
    ms_ot_amount = fields.Float(string='Overtime amount', compute='_compute_ms_overtime', store=True, digits=(16, 2))

    @api.depends('check_in', 'check_out', 'employee_id', 'employee_id.resource_calendar_id',
                 'employee_id.ms_basic_wage', 'employee_id.company_id')
    def _compute_ms_overtime(self):
        for att in self:
            att.update(att._ms_overtime_values())

    def _ms_overtime_values(self):
        vals = {'ms_day_type': 'normal', 'ms_late_minutes': 0.0, 'ms_ot_day_hours': 0.0,
                'ms_ot_night_hours': 0.0, 'ms_ot_amount': 0.0}
        emp = self.employee_id
        if not emp or not self.check_in or not self.check_out:
            return vals
        company = emp.company_id or self.env.company
        calendar = emp.resource_calendar_id or company.resource_calendar_id
        tz = pytz.timezone(calendar.tz or 'UTC')
        local_in = pytz.utc.localize(self.check_in).astimezone(tz).replace(tzinfo=None)
        local_out = pytz.utc.localize(self.check_out).astimezone(tz).replace(tzinfo=None)
        day = local_in.date()
        hourly, daily = emp.ms_hourly_wage, emp.ms_daily_wage
        worked = (local_out - local_in).total_seconds() / 3600.0

        holidays = self.env['resource.calendar.leaves'].search([
            ('resource_id', '=', False), ('calendar_id', '=', False),
            ('date_from', '<=', self.check_out), ('date_to', '>=', self.check_in)])
        planned = calendar.attendance_ids.filtered(
            lambda a: not a.display_type and int(a.dayofweek) == day.weekday())
        if holidays:
            vals.update(ms_day_type='holiday', ms_ot_day_hours=worked, ms_ot_amount=company.ms_holiday_rate * daily)
            return vals
        if not planned:
            vals.update(ms_day_type='rest', ms_ot_day_hours=worked, ms_ot_amount=company.ms_rest_day_rate * daily)
            return vals

        starts = [_day_at(day, a.hour_from) for a in planned]
        ends = [_day_at(day, a.hour_to) for a in planned]
        vals['ms_late_minutes'] = max(0.0, (local_in - min(starts)).total_seconds() / 60.0)
        planned_end = max(ends)
        if local_out > planned_end:
            ot_start = max(planned_end, local_in)
            total = (local_out - ot_start).total_seconds() / 3600.0
            night_from = _hour_to_time(company.ms_night_from)
            night_to = _hour_to_time(company.ms_night_to)
            night = 0.0
            for d in (day - timedelta(days=1), day, day + timedelta(days=1)):
                night += _overlap_hours(ot_start, local_out,
                                        datetime.combine(d, night_from),
                                        datetime.combine(d + timedelta(days=1), night_to))
            night = min(night, total)
            day_h = total - night
            vals.update(ms_ot_day_hours=day_h, ms_ot_night_hours=night,
                        ms_ot_amount=(day_h * company.ms_ot_day_rate + night * company.ms_ot_night_rate) * hourly)
        return vals
