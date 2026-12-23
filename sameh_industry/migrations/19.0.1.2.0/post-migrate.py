from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Pictures saved before are stored again as WebP, really resized."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["sameh.industry"]._ss_shrink_images()
