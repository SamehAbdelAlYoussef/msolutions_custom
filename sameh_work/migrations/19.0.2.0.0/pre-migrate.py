from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """The first form extended the one of sameh_seo with a field that is gone.
    Left in place until the end of the update it would break other forms."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    view = env.ref("sameh_work.case_study_view_form", raise_if_not_found=False)
    if view:
        view.unlink()
