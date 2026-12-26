from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    state = fields.Selection([
        ('draft', 'Draft'),
        ('ready', 'Ready'),
        ('close', 'Done'),
        ('paid', 'Paid'),
        ('cancel', 'Cancelled'),
    ], string='Status', index=True, readonly=True, copy=False, tracking=True, default='draft')
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')
    total_gross = fields.Monetary(string='Total Gross', compute='_compute_totals')
    total_deductions = fields.Monetary(string='Total Deductions', compute='_compute_totals')
    total_net = fields.Monetary(string='Total Net', compute='_compute_totals')
    payslip_count = fields.Integer(string='Payslips', compute='_compute_totals')
    pending_count = fields.Integer(string='To Validate', compute='_compute_totals')

    @api.depends('slip_ids.state', 'slip_ids.line_ids.total', 'slip_ids.line_ids.code')
    def _compute_totals(self):
        for run in self:
            slips = run.slip_ids.filtered(lambda s: s.state != 'cancel')
            lines = slips.mapped('line_ids')
            gross = sum(l.total for l in lines if l.code == 'GROSS')
            net = sum(l.total for l in lines if l.code == 'NET')
            run.payslip_count = len(run.slip_ids)
            run.pending_count = len(run.slip_ids.filtered(lambda s: s.state in ('draft', 'verify')))
            run.total_gross = gross
            run.total_net = net
            run.total_deductions = gross - net

    @api.model
    def _ms_cycle_dates(self):
        return self.env.company._ms_current_cycle_dates()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'date_start' in fields_list or 'date_end' in fields_list:
            start, end = self._ms_cycle_dates()
            if 'date_start' in fields_list:
                res['date_start'] = start
            if 'date_end' in fields_list:
                res['date_end'] = end
        if 'struct_id' in fields_list and not res.get('struct_id'):
            struct = self.env.ref('ms_hr_payroll.ms_hr_struct_regular', raise_if_not_found=False)
            if struct:
                res['struct_id'] = struct.id
        if 'name' in fields_list and not res.get('name') and res.get('date_start') and res.get('date_end'):
            res['name'] = _('Payroll Batch %s - %s') % (res['date_start'], res['date_end'])
        return res

    @api.model_create_multi
    def create(self, vals_list):
        start, end = self._ms_cycle_dates()
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            if not vals.get('date_start'):
                vals['date_start'] = start
            if not vals.get('date_end'):
                vals['date_end'] = end
            if not vals.get('name'):
                vals['name'] = _('Payroll Batch %s - %s') % (
                    vals['date_start'], vals['date_end'])
            prepared.append(vals)
        return super().create(prepared)

    def action_generate_payslips(self):
        for run in self:
            if run.state not in ('draft', 'ready'):
                raise UserError(_('Payslips can only be generated while the pay run is in draft.'))
            if not run.date_start or not run.date_end:
                raise UserError(_('Set the period first.'))
            existing = set(run.slip_ids.filtered(lambda s: s.state != 'cancel').mapped('employee_id').ids)
            employees = self.env['hr.employee'].search([('company_id', '=', run.company_id.id)])
            created = self.env['hr.payslip']
            skipped = []
            for emp in employees:
                if emp.id in existing:
                    continue
                struct_id = run.struct_id
                vals = self.env['hr.payslip'].with_context(contract=True).get_payslip_vals(
                    run.date_start, run.date_end, emp.id,
                    contract_id=False,
                    struct_id=[struct_id.id] if struct_id else False)
                val = vals.get('value', {})
                if not val.get('contract_id') or not val.get('struct_id'):
                    skipped.append(emp.name)
                    continue
                val.update({
                    'employee_id': emp.id,
                    'payslip_run_id': run.id,
                    'date_from': run.date_start,
                    'date_to': run.date_end,
                    'credit_note': run.credit_note,
                    'company_id': emp.company_id.id,
                    'input_line_ids': [(0, 0, x) for x in val.get('input_line_ids', [])],
                    'worked_days_line_ids': [(0, 0, x) for x in val.get('worked_days_line_ids', [])],
                })
                val.pop('line_ids', None)
                created |= self.env['hr.payslip'].create(val)
            if created:
                created._compute_name()
                created.compute_sheet()
                run.state = 'ready'
            msg = _('Generated %s payslip(s).') % len(created)
            if skipped:
                msg += ' ' + _('Skipped %s employee(s) without a contract/structure.') % len(skipped)
            run.message_post(body=msg)
        return True

    def action_compute_all(self):
        for run in self:
            if run.state in ('close', 'paid', 'cancel'):
                raise UserError(_('Cannot compute payslips of this pay run.'))
            slips = run.slip_ids.filtered(lambda s: s.state in ('draft', 'verify'))
            if slips:
                slips.compute_sheet()
                if run.state == 'draft':
                    run.state = 'ready'
        return True

    def action_validate(self):
        for run in self:
            if run.state != 'ready':
                raise UserError(_('Compute the pay run before validating.'))
            if not run.slip_ids:
                raise UserError(_('Generate payslips before validating.'))
            if any(s.state not in ('verify', 'done', 'cancel') for s in run.slip_ids):
                raise UserError(_('Some payslips are not computed yet.'))
            for slip in run.slip_ids.filtered(lambda s: s.state == 'verify'):
                slip.action_payslip_done()
        return self.write({'state': 'close'})

    def close_payslip_run(self):
        for run in self:
            if not run.slip_ids:
                raise UserError(_('Generate payslips before validating.'))
            pending = run.slip_ids.filtered(lambda s: s.state in ('draft', 'verify'))
            if pending:
                raise UserError(_('Validate all payslips before closing the pay run (%s pending).') % len(pending))
        return self.write({'state': 'close'})

    def action_mark_paid(self):
        for run in self:
            if run.state != 'close':
                raise UserError(_('Validate the pay run before paying.'))
            run.slip_ids.write({'paid': True, 'paid_date': fields.Date.context_today(run)})
        return self.write({'state': 'paid'})

    action_pay = action_mark_paid

    def action_unpaid(self):
        for run in self:
            if run.state != 'paid':
                raise UserError(_('Only paid pay runs can be marked as unpaid.'))
            run.slip_ids.write({'paid': False, 'paid_date': False})
        return self.write({'state': 'close'})

    def action_cancel_run(self):
        for run in self:
            if run.state not in ('draft', 'ready', 'close'):
                raise UserError(_('Only open or closed pay runs can be cancelled.'))
        return self.write({'state': 'cancel'})

    def draft_payslip_run(self):
        for run in self:
            if run.state == 'paid':
                raise UserError(_('A paid pay run cannot be reset to draft.'))
            for slip in run.slip_ids:
                slip.action_payslip_draft()
            run.slip_ids.write({'paid': False, 'paid_date': False})
        return self.write({'state': 'draft'})
