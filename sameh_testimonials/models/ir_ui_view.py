from lxml import html

from odoo import models

from .ir_qweb import SNIPPET, empty_block, find_blocks


class IrUiView(models.Model):
    _inherit = "ir.ui.view"

    def save(self, value, xpath=None):
        """Store the block empty: its reviews are read again at each rendering.

        Otherwise the page would keep a copy of what the editor was seeing,
        sample texts included.
        """
        if value and SNIPPET in value:
            root = html.fromstring(value, parser=html.HTMLParser(encoding="utf-8"))
            for block in find_blocks(root):
                empty_block(block)
            value = html.tostring(root, encoding="unicode")
        return super().save(value, xpath=xpath)
