from lxml import etree
from markupsafe import Markup

from odoo import api, models

SNIPPET = "s_sameh_credentials"


def find_blocks(root):
    return root.xpath(
        "descendant-or-self::*[contains(concat(' ', normalize-space(@class), ' '), $name)]",
        name=f" {SNIPPET} ",
    )


def empty_block(block):
    for child in list(block):
        block.remove(child)
    block.text = None


class IrQweb(models.AbstractModel):
    _inherit = "ir.qweb"

    def _get_template(self, template):
        """Fill every certificates block from the records.

        In the page the block is a plain empty <section>, so the page stays
        fully editable. The directives are only added to the compiled copy,
        after the editor's branding was computed.
        """
        element, document, ref = super()._get_template(template)
        for block in find_blocks(element):
            empty_block(block)
            block.set("t-if", "env['sameh.credential']._visible(home=True)")
            etree.SubElement(block, "t", {"t-call": "sameh_credentials.block"})
        return element, document, ref


class IrQwebFieldHtml(models.AbstractModel):
    _inherit = "ir.qweb.field.html"

    @api.model
    def value_to_html(self, value, options):
        """Same for a block dropped in a text field, such as a blog post."""
        res = super().value_to_html(value, options)
        if not res or SNIPPET not in res:
            return res
        body = etree.fromstring("<body>%s</body>" % res, etree.HTMLParser())[0]
        visible = self.env["sameh.credential"]._visible(home=True)
        for block in find_blocks(body):
            empty_block(block)
            if visible:
                inner = self.env["ir.qweb"]._render("sameh_credentials.block")
                block.extend(etree.fromstring("<body>%s</body>" % inner, etree.HTMLParser())[0])
            else:
                block.tag = "div"
                block.attrib.clear()
        return Markup(etree.tostring(body, encoding="unicode", method="html")[6:-7])
