from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class HrLeaveType(models.Model):
    _inherit = 'hr.leave.type'

    ms_requires_notice = fields.Boolean(string='Requires advance notice',
                                        help='Requests must be submitted at least company notice hours ahead.')


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    @api.constrains('holiday_status_id', 'request_date_from')
    def _check_ms_notice(self):
        now = fields.Datetime.now()
        for leave in self:
            if leave.holiday_status_id.ms_requires_notice and leave.request_date_from:
                company = leave.employee_id.company_id or self.env.company
                start = fields.Datetime.to_datetime(leave.request_date_from)
                if start - now < timedelta(hours=company.ms_leave_notice_hours or 0):
                    raise ValidationError(_('Leave must be requested at least %s hours in advance.')
                                          % int(company.ms_leave_notice_hours))
