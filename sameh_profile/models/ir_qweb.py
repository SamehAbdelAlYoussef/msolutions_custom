from lxml import etree

from odoo import models


class IrQweb(models.AbstractModel):
    _inherit = "ir.qweb"

    def _get_template(self, template):
        """Put "What I offer" before the services of the home page. Only the compiled
        copy is changed, so it also shows on a home page the editor made its own copy of."""
        element, document, ref = super()._get_template(template)
        for section in element.xpath("//section[contains(concat(' ', normalize-space(@class), ' '), ' sh-serv ')]"):
            section.addprevious(etree.Element("t", {"t-call": "sameh_profile.offer_section"}))
        return element, document, ref
