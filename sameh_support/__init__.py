from . import controllers, models


def post_init_hook(env):
    """The owner follows the team, so Odoo notifies them of every new ticket."""
    team = env.ref("sameh_support.team_website", raise_if_not_found=False)
    admin = env.ref("base.user_admin", raise_if_not_found=False)
    if team and admin:
        team.message_subscribe(partner_ids=admin.partner_id.ids)
