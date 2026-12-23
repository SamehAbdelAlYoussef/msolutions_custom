from odoo import fields, models


class HelpdeskTicket(models.Model):
    _inherit = "helpdesk.ticket"

    odoo_version = fields.Selection(
        [("20", "Odoo 20"), ("19", "Odoo 19"), ("18", "Odoo 18"), ("17", "Odoo 17"),
         ("16", "Odoo 16"), ("other", "Another version"), ("unknown", "I do not know")],
        string="Odoo Version",
    )
    # Keyed hash of the visitor's address, never the address itself: only used to
    # count how many tickets one connection opened in the last hour.
    support_source = fields.Char(index="btree_not_null", copy=False, groups="base.group_system")


class HelpdeskCategory(models.Model):
    _inherit = "helpdesk.ticket.category"

    support_articles = fields.Char(
        string="Help Articles",
        help="Blog posts offered on the support page before the form, separated by commas. "
        "Give the number at the end of the post's address, or its external ID. "
        "Posts that do not exist or are not published are skipped.",
    )
