from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Pictures saved before are stored again as WebP, really resized."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    for screen in env["sameh.case.study.image"].search([]):
        screen.image_1920 = screen.image_1920
