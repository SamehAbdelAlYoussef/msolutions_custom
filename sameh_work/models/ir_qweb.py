from lxml import etree, html

from odoo import models

SECTION = "sh-work"


def find_sections(root):
    return root.xpath("descendant-or-self::section[contains(concat(' ', normalize-space(@class), ' '), ' %s ')]" % SECTION)


def empty_section(section):
    for child in list(section):
        section.remove(child)
    section.text = None


class IrQweb(models.AbstractModel):
    _inherit = "ir.qweb"

    def _get_template(self, template):
        """Fill the "Work" section of the home page from the projects.

        Only the compiled copy is changed, after the editor's branding was
        computed: the page itself stays one editable zone, whether it is the
        original view or the copy the editor made for one website.
        """
        element, document, ref = super()._get_template(template)
        for section in find_sections(element):
            empty_section(section)
            section.set("t-if", "env['sameh.case.study']._sw_home()[0]")
            etree.SubElement(section, "t", {"t-call": "sameh_work.home_section"})
        return element, document, ref


class IrUiView(models.Model):
    _inherit = "ir.ui.view"

    def save(self, value, xpath=None):
        """Store the section empty: its projects are read at each rendering."""
        if value and SECTION in value:
            root = html.fromstring(value, parser=html.HTMLParser(encoding="utf-8"))
            for section in find_sections(root):
                empty_section(section)
            value = html.tostring(root, encoding="unicode")
        return super().save(value, xpath=xpath)
