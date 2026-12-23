from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """An upgrade keeps the old translation of a renamed menu."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    menu = env.ref("sameh_ai.menu_root", raise_if_not_found=False)
    for code, _name in env["res.lang"].get_installed():
        if menu and code.startswith("ar"):
            menu.with_context(lang=code).name = "استوديو الذكاء الاصطناعي"
