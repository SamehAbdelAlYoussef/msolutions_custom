import base64
import json
from pathlib import Path

from odoo.tools.misc import file_path

FOLDER = Path(__file__).parent


def post_init_hook(env):
    """The first offers, already approved. They are plain records from then on:
    a later update of the module does not bring back an offer that was changed or deleted."""
    create_offers(env, _items())


def _items():
    return json.loads((FOLDER / "data" / "offers.json").read_text(encoding="utf-8"))


def _picture(name):
    """A picture of this module, or one of Sameh Content when that module is there."""
    try:
        path = file_path(name if "/" in name else "sameh_ads/static/src/img/%s.webp" % name)
    except FileNotFoundError:
        return False
    return base64.b64encode(Path(path).read_bytes())


def _arabic(env):
    return [code for code, _name in env["res.lang"].get_installed() if code.startswith("ar")]


def add_pictures(env, offer, item):
    """The set of pictures behind the first one."""
    texts = json.loads((FOLDER / "data" / "pictures.json").read_text(encoding="utf-8"))
    for number, name in enumerate(item.get("pictures", []), 1):
        data = _picture(name)
        if data:
            picture = env["sameh.ad.picture"].create({"ad_id": offer.id, "sequence": number, "image": data, "alt": texts[name]["en"]})
            for code in _arabic(env):
                picture.with_context(lang=code).alt = texts[name]["ar"]


def create_offers(env, items):
    env = env(context=dict(env.context, lang="en_US"))
    services = {service.slug: service for service in env["sameh.service"].with_context(active_test=False).search([])}
    for item in items:
        service = services.get(item.get("service"))
        picture = _picture(item["picture"])
        if not picture or "/" in item["picture"] and not service:
            continue
        texts = item["texts"]
        wanted = [services[slug].id for slug in item.get("on_services", []) if slug in services]
        offer = env["sameh.ad"].create({
            **{name: text["en"] for name, text in texts.items()},
            "name": item["name"], "service_id": service.id if service else False,
            # The page of the service may not exist on this database.
            "link_type": item["link_type"] if service or item["link_type"] == "whatsapp" else "page",
            "link": False if service or item["link_type"] == "whatsapp" else "/contactus",
            "image_1920": picture, "image_phone": "/" not in item["picture"] and _picture(item["picture"] + "-phone"),
            "search_words": item.get("search_words") or False,
            "show_strip": item.get("strip", True), "show_side": item["side"], "show_corner": item["corner"],
            "whatsapp_too": item.get("whatsapp_too", False), "show_available": item.get("show_available", False),
            "target": item["target"], "service_ids": [(6, 0, wanted)],
            "country_ids": [(6, 0, env["res.country"].search([("code", "in", item.get("countries", []))]).ids)],
            "industry_slugs": item.get("industries"),
            "on_posts": item.get("on_posts", False), "on_projects": item.get("on_projects", False),
            "priority": item["priority"], "state": "approved",
        })
        for code in _arabic(env):
            offer.with_context(lang=code).write({name: text["ar"] for name, text in texts.items()})
        add_pictures(env, offer, item)
