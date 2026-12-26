from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    # Overtime and wage rules (all configurable per company, no country hardcoded)
    ms_wage_month_days = fields.Float(string='Days per month for daily wage', default=30.0)
    ms_wage_day_hours = fields.Float(string='Hours per day for hourly wage', default=8.0)
    ms_ot_day_rate = fields.Float(string='Day overtime multiplier', default=1.5, digits=(16, 4))
    ms_ot_night_rate = fields.Float(string='Night overtime multiplier', default=1.5, digits=(16, 4))
    ms_rest_day_rate = fields.Float(string='Rest day work multiplier', default=2.0, digits=(16, 4))
    ms_holiday_rate = fields.Float(string='Official holiday work multiplier', default=2.0, digits=(16, 4))
    ms_night_from = fields.Float(string='Night start (hour)', default=21.0)
    ms_night_to = fields.Float(string='Night end (hour)', default=6.0)
    # Leave notice
    ms_leave_notice_hours = fields.Float(string='Leave notice period (hours)', default=48.0)
    # Sanctions engine
    ms_repeat_window_months = fields.Integer(string='Repeat window (months)', default=6)
    ms_max_deduction_days = fields.Float(string='Maximum monthly deduction (days)', default=5.0)
    ms_investigation_window_days = fields.Integer(string='Penalty signing window after investigation (days)', default=30)
    ms_double_after_occurrence = fields.Integer(string='Double penalty after occurrence', default=4)
