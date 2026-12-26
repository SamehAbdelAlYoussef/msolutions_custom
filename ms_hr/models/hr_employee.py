from odoo import api, fields, models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    ms_basic_wage = fields.Float(string='Monthly basic wage', digits=(16, 2))
    ms_daily_wage = fields.Float(string='Daily wage', compute='_compute_ms_wages', digits=(16, 4))
    ms_hourly_wage = fields.Float(string='Original hourly wage', compute='_compute_ms_wages', digits=(16, 4))
    ms_join_date = fields.Date(string='Work start date', default=fields.Date.context_today)
    ms_violation_ids = fields.One2many('ms.hr.violation', 'employee_id', string='Violations')

    @api.depends('ms_basic_wage', 'company_id')
    def _compute_ms_wages(self):
        for emp in self:
            company = emp.company_id or self.env.company
            emp.ms_daily_wage = emp.ms_basic_wage / (company.ms_wage_month_days or 30.0)
            emp.ms_hourly_wage = emp.ms_daily_wage / (company.ms_wage_day_hours or 8.0)
