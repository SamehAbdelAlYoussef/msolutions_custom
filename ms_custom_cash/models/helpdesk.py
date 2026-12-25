from odoo import api, fields, models, _


class HelpdeskTicketTeam(models.Model):
    _inherit = 'helpdesk.ticket.team'

    ms_auto_repair = fields.Boolean(string='Open a repair order automatically for each ticket', default=True,
                                    help='When a ticket is opened, a repair order linked to it is created.')


class HelpdeskTicket(models.Model):
    _inherit = 'helpdesk.ticket'

    ms_previous_product_ids = fields.Many2many(
        'product.product', 'ms_helpdesk_ticket_prev_product_rel', 'ticket_id', 'product_id',
        string='Previous products received by the customer')
    repair_ids = fields.One2many('repair.order', 'ticket_id', string='Repair orders', copy=False)
    ms_repair_count = fields.Integer(compute='_compute_ms_repair_count', compute_sudo=True, string='Repairs')

    @api.depends('repair_ids')
    def _compute_ms_repair_count(self):
        for ticket in self:
            ticket.ms_repair_count = len(ticket.repair_ids)

    @api.model_create_multi
    def create(self, vals_list):
        tickets = super().create(vals_list)
        for ticket in tickets:
            if not ticket.team_id or ticket.team_id.ms_auto_repair:
                ticket._ms_create_repair()
        return tickets

    def _ms_create_repair(self):
        """One repair order per selected product, or a single one without product to be completed later.
        In sudo: tickets are also opened from the portal, by email and by users without inventory rights."""
        self.ensure_one()
        ticket = self.sudo()
        if not ticket.repair_ids:
            goods = ticket.ms_previous_product_ids.filtered(lambda p: p.type == 'consu')
            self.env['repair.order'].sudo().with_company(ticket.company_id).create([{
                'product_id': product.id if product else False,
                'partner_id': ticket.partner_id.id,
                'ticket_id': ticket.id,
                'company_id': ticket.company_id.id,
                'internal_notes': ticket.description,
            } for product in (goods or [False])])
        return ticket.repair_ids

    def action_ms_view_repairs(self):
        self.ensure_one()
        action = {'type': 'ir.actions.act_window', 'name': _('Repair orders'), 'res_model': 'repair.order',
                  'view_mode': 'list,form', 'domain': [('ticket_id', '=', self.id)],
                  'context': {'default_ticket_id': self.id, 'default_partner_id': self.partner_id.id}}
        if len(self.repair_ids) == 1:
            action.update(view_mode='form', res_id=self.repair_ids.id)
        return action
