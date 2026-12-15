from odoo import SUPERUSER_ID, api

from odoo.addons.msolutions_theme import setup_site_content


def migrate(cr, version):
    setup_site_content(api.Environment(cr, SUPERUSER_ID, {}))
