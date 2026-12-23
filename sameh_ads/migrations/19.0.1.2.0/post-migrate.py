from odoo import SUPERUSER_ID, api
from odoo.addons.sameh_ads import hooks


def migrate(cr, version):
    """One offer for every service; search words and a set of pictures for the offers that were there."""
    env = api.Environment(cr, SUPERUSER_ID, {"lang": "en_US"})
    offers = {offer.name: offer for offer in env["sameh.ad"].with_context(active_test=False).search([])}
    new = []
    for item in hooks._items():
        offer = offers.get(item["name"])
        if offer:
            if not offer.search_words:
                offer.search_words = item.get("search_words") or False
            if not offer.picture_ids:
                hooks.add_pictures(env, offer, item)
        elif "/" in item["picture"]:
            new.append(item)
    hooks.create_offers(env, new)
