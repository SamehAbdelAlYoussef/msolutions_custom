from odoo import api, fields, models
from odoo.fields import Domain


class ResPartner(models.Model):
    _inherit = 'res.partner'

    ms_code = fields.Char(string='Customer code', index=True, copy=False)
    ms_national_id = fields.Char(string='National ID', index=True, copy=False)
    ms_meta_id = fields.Char(string='Meta sender ID', index='btree_not_null', copy=False, readonly=True)

    @api.model
    def _search_display_name(self, operator, value):
        """Customers are also found by code, national ID and phone, the phone being typed with or without country code."""
        domain = super()._search_display_name(operator, value)
        if domain is NotImplemented or not value or operator not in ('ilike', '=ilike', 'like', '=like', '=', 'in'):
            return domain
        extra = [Domain(fname, operator, value) for fname in ('ms_code', 'ms_national_id', 'phone')]
        if operator == 'ilike' and isinstance(value, str) and not set(value) - set('0123456789+-() '):
            digits = ''.join(c for c in value if c.isdigit()).lstrip('0')
            if len(digits) >= 5:
                extra.append(Domain('phone_sanitized', 'ilike', digits))
        return Domain.OR([Domain(domain), *extra])

    @api.depends_context('ms_address_only')
    def _compute_display_name(self):
        """Delivery address field of the sales order: the address itself, without the customer's name."""
        super()._compute_display_name()
        if self.env.context.get('ms_address_only'):
            for partner in self:
                parts = [partner.name if partner.type == 'delivery' else False,
                         partner.street, partner.street2, partner.city, partner.state_id.name]
                address = ', '.join(p for p in parts if p)
                if address:
                    partner.display_name = address
