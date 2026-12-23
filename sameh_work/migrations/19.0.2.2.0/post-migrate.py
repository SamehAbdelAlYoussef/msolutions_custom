from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Pictures of client websites saved before get their small copy for phones."""
    env = api.Environment(cr, SUPERUSER_ID, {"active_test": False, "bin_size": False, "sw_capture": True})
    for work in env["sameh.case.study"].search([("preview_image", "!=", False)]):
        work.preview_image = work.preview_image
