from odoo import api, fields, models


class ProductCategory(models.Model):
    _inherit = 'product.category'

    ms_for_repair = fields.Boolean(string='Show in repair orders',
                                   help='Only products of the categories flagged here, and of their sub-categories, '
                                        'can be repaired. While no category is flagged, all products can.')


class RepairOrder(models.Model):
    _inherit = 'repair.order'

    ticket_id = fields.Many2one('helpdesk.ticket', string='Ticket', index='btree_not_null', copy=False)
    ms_repair_categ_ids = fields.Many2many('product.category', compute='_compute_ms_repair_categ_ids')
    product_id = fields.Many2one(
        domain="[('type', '=', 'consu'), ('categ_id', 'in', ms_repair_categ_ids), "
               "'|', ('company_id', '=', company_id), ('company_id', '=', False), "
               "'|', ('id', 'in', picking_product_ids), ('id', '=?', picking_product_id)]")

    @api.depends('company_id')
    def _compute_ms_repair_categ_ids(self):
        Category = self.env['product.category']
        flagged = Category.search([('ms_for_repair', '=', True)])
        self.ms_repair_categ_ids = Category.search([('id', 'child_of', flagged.ids)] if flagged else [])

    def action_ms_start_repair(self):
        """Actions menu: confirm the repair if needed, then start it."""
        for repair in self.filtered(lambda r: r.state in ('draft', 'confirmed')):
            repair.action_repair_start()
