from odoo import SUPERUSER_ID, api

from odoo.addons.sameh_content.hooks import load_content


def migrate(cr, version):
    """Runs at every new version of the module: loads what is new, fills what is
    empty and applies corrections.json. Texts the owner changed are kept."""
    load_content(api.Environment(cr, SUPERUSER_ID, {}))
