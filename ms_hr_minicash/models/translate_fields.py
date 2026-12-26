from odoo import fields, models


class ResourceCalendar(models.Model):
    _inherit = 'resource.calendar'

    name = fields.Char(required=True, translate=True)


class ResourceCalendarLeaves(models.Model):
    _inherit = 'resource.calendar.leaves'

    name = fields.Char(translate=True)


class HrLeaveAccrualPlan(models.Model):
    _inherit = 'hr.leave.accrual.plan'

    name = fields.Char(required=True, translate=True)
