from odoo import fields, models


class MsBranch(models.Model):
    _name = 'ms.branch'
    _description = 'Branch'

    name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    user_ids = fields.One2many('res.users', 'ms_branch_id', string='Users')


class ResUsers(models.Model):
    _inherit = 'res.users'

    ms_branch_id = fields.Many2one('ms.branch', string='Branch')

    def _get_invalidation_fields(self):
        # the branch is used by record rules, whose domains are cached
        return super()._get_invalidation_fields() | {'ms_branch_id'}


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    ms_branch_id = fields.Many2one('ms.branch', string='Branch', index=True,
                                   default=lambda s: s.env.user.ms_branch_id)
