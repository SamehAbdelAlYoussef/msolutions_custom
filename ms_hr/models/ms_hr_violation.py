from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class MsHrViolationType(models.Model):
    _name = 'ms.hr.violation.type'
    _description = 'Violation Type'
    _order = 'code'

    code = fields.Char(required=True)
    name = fields.Char(string='Violation', required=True, translate=True)
    category = fields.Char(string='Category')
    level_ids = fields.One2many('ms.hr.violation.level', 'type_id', string='Penalty levels')
    active = fields.Boolean(default=True)

    _code_uniq = models.Constraint('unique(code)', 'Violation code must be unique.')


class MsHrViolationLevel(models.Model):
    _name = 'ms.hr.violation.level'
    _description = 'Penalty Level of a Violation'
    _order = 'type_id, level'

    type_id = fields.Many2one('ms.hr.violation.type', required=True, ondelete='cascade')
    level = fields.Selection([('1', 'First time'), ('2', 'Second time'), ('3', 'Third time'), ('4', 'Fourth time')],
                             required=True)
    penalty = fields.Char(string='Penalty', required=True, translate=True)
    days = fields.Float(string='Days deducted from basic wage', digits=(16, 2))
    is_warning = fields.Boolean(string='Written warning')
    needs_review = fields.Boolean(string='Needs review')


class MsHrViolation(models.Model):
    _name = 'ms.hr.violation'
    _description = 'Employee Violation'
    _order = 'date desc, id desc'
    _inherit = ['mail.thread']

    name = fields.Char(compute='_compute_name', store=True)
    employee_id = fields.Many2one('hr.employee', required=True, index=True, tracking=True)
    company_id = fields.Many2one(related='employee_id.company_id', store=True)
    type_id = fields.Many2one('ms.hr.violation.type', string='Violation', required=True, tracking=True)
    date = fields.Date(string='Violation date', required=True, default=fields.Date.context_today, tracking=True)
    description = fields.Text(string='Facts')
    investigation_done = fields.Boolean(string='Investigation completed in writing', tracking=True)
    investigation_date = fields.Date(string='Investigation end date')
    state = fields.Selection([('draft', 'Draft'), ('confirmed', 'Confirmed'), ('cancelled', 'Cancelled')],
                             default='draft', required=True, tracking=True)
    occurrence = fields.Integer(string='Occurrence no.', compute='_compute_preview')
    preview_penalty = fields.Char(string='Due penalty', compute='_compute_preview')
    preview_days = fields.Float(string='Due deduction days', compute='_compute_preview', digits=(16, 2))
    needs_hr_decision = fields.Boolean(compute='_compute_preview')
    applied_level = fields.Char(string='Applied penalty level', readonly=True)
    applied_penalty = fields.Char(string='Applied penalty', readonly=True)
    applied_days = fields.Float(string='Deduction days', readonly=True, digits=(16, 2))
    applied_amount = fields.Float(string='Deduction amount', readonly=True, digits=(16, 2))
    notice_date = fields.Date(string='Written notice date', readonly=True)

    @api.depends('employee_id', 'type_id', 'date')
    def _compute_name(self):
        for rec in self:
            rec.name = '%s - %s' % (rec.employee_id.name or '', rec.type_id.code or '')

    def _rules(self):
        company = self.employee_id.company_id or self.env.company
        return company

    def _previous_same_violations(self):
        self.ensure_one()
        if not self.date or not self.employee_id or not self.type_id:
            return self.browse()
        months = self._rules().ms_repeat_window_months or 6
        return self.search([
            ('employee_id', '=', self.employee_id.id), ('type_id', '=', self.type_id.id),
            ('state', '=', 'confirmed'), ('id', '!=', self.id),
            ('date', '<', self.date), ('date', '>=', self.date - relativedelta(months=months))])

    def _level_for(self, occurrence):
        self.ensure_one()
        max_level = min(max(occurrence, 1), 4)
        return self.type_id.level_ids.filtered(lambda l: l.level == str(max_level))[:1]

    def _days_for(self, occurrence, lvl):
        double_after = self._rules().ms_double_after_occurrence or 4
        return lvl.days * 2 if occurrence > double_after else lvl.days

    @api.depends('employee_id', 'type_id', 'date', 'state')
    def _compute_preview(self):
        for rec in self:
            if not rec.type_id or not rec.employee_id:
                rec.occurrence, rec.preview_penalty, rec.preview_days, rec.needs_hr_decision = 0, False, 0.0, False
                continue
            occ = len(rec._previous_same_violations()) + 1
            lvl = rec._level_for(occ)
            rec.occurrence = occ
            rec.preview_penalty = lvl.penalty
            rec.needs_hr_decision = occ > (rec._rules().ms_double_after_occurrence or 4)
            rec.preview_days = rec._days_for(occ, lvl) if lvl else 0.0

    def action_confirm(self):
        for rec in self:
            company = rec._rules()
            occ = len(rec._previous_same_violations()) + 1
            lvl = rec._level_for(occ)
            if not lvl:
                raise ValidationError(_('No penalty level is defined for this violation.'))
            if not lvl.is_warning and not rec.investigation_done:
                raise ValidationError(_('A penalty other than a warning requires a written investigation with the employee.'))
            window = company.ms_investigation_window_days or 30
            if rec.investigation_date and (rec.date - rec.investigation_date).days > window:
                raise ValidationError(_('The penalty cannot be signed more than %s days after the investigation ended.') % window)
            days = rec._days_for(occ, lvl)
            amount = days * rec.employee_id.ms_daily_wage
            if days:
                month_start = rec.date.replace(day=1)
                month_end = month_start + relativedelta(months=1)
                others = rec.search([
                    ('employee_id', '=', rec.employee_id.id), ('state', '=', 'confirmed'),
                    ('id', '!=', rec.id), ('date', '>=', month_start), ('date', '<', month_end)])
                used = sum(others.mapped('applied_days'))
                cap = company.ms_max_deduction_days or 5
                if used + days > cap:
                    raise ValidationError(_(
                        'The deduction exceeds the monthly maximum (%(cap)s days). Already deducted for this employee: %(used)s day(s).',
                        cap=cap, used=used))
            double_after = company.ms_double_after_occurrence or 4
            rec.write({
                'state': 'confirmed',
                'applied_level': lvl.level,
                'applied_penalty': lvl.penalty + (_(' (penalty doubled or heavier penalty - management decision)') if occ > double_after else ''),
                'applied_days': days,
                'applied_amount': amount,
                'notice_date': fields.Date.context_today(rec),
            })

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset_draft(self):
        self.write({'state': 'draft', 'applied_level': False, 'applied_penalty': False,
                    'applied_days': 0.0, 'applied_amount': 0.0, 'notice_date': False})
