from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Pictures saved before are stored again as WebP, really resized."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    for model in ("sameh.service", "sameh.case.study", "sameh.country.page", "sameh.page"):
        env[model]._ss_shrink_images()
