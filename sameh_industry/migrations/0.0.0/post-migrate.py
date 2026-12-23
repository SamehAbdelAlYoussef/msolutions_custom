from odoo import SUPERUSER_ID, api

from odoo.addons.sameh_industry.hooks import correct_industries


def migrate(cr, version):
    """Runs at every new version: applies corrections.json where the text is
    still the loaded one. Texts the owner changed are kept."""
    correct_industries(api.Environment(cr, SUPERUSER_ID, {}))
