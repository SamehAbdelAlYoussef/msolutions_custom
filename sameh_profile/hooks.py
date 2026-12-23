"""First content and the menu, once, at installation. After that both belong to the owner."""
import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IMAGES = ROOT / "static" / "src" / "img"
SOURCE, ARABIC = "en_US", "ar_001"
MENU = {"en": "Profile", "ar": "البروفايل"}
CHILDREN = [("What I offer", "ماذا أقدم لك", "/profile#offer"), ("Websites", "مواقع بنيتها", "/profile#websites"), ("Clients", "عملاء عملت معهم", "/profile#clients")]
MOVED = ("/work", "/about")
PAGE = {
    "name": ("Profile", "البروفايل"),
    "h1": ("Odoo websites I built and clients I worked with", "مواقع بنيتها على أودو وعملاء عملت معهم"),
    "summary": ("Real websites you can open now, and the companies I worked with.",
                "مواقع حقيقية يمكنك فتحها الآن، والشركات التي عملت معها."),
    "website_meta_title": ("Odoo Websites and Clients of Sameh Abdelaal", "مواقع أودو وعملاء سامح عبدالعال"),
    "website_meta_description": (
        "Websites built on Odoo for companies in Egypt and Qatar, and clients in furniture, kitchens, food and real estate. Open them and see.",
        "مواقع مبنية على أودو لشركات في مصر وقطر، وعملاء في الأثاث والمطابخ والأغذية والعقارات. افتحها وشاهد بنفسك."),
}


def post_init_hook(env):
    env = env(context=dict(env.context, lang=SOURCE))
    load_items(env)
    load_clients(env)
    load_offers(env)
    load_page(env)
    setup_menus(env)
    env["ir.attachment"].sudo().search([("type", "=", "binary"), ("url", "=like", "/sitemap-%.xml")]).unlink()


def uninstall_hook(env):
    """Work and About go back to the bar, the Profile menu goes with its page."""
    menus = env["website.menu"].search([("parent_id", "!=", False), ("child_id.url", "=like", "/profile%")])
    for menu in menus:
        menu.child_id.filtered(lambda child: child.url in MOVED).write({"parent_id": menu.parent_id.id})
    for menu in menus:
        # Never "#" as its address: with a default menu Odoo also removes every website menu of the same address.
        menu.exists().unlink()


def _arabic(env):
    return ARABIC in dict(env["res.lang"].get_installed())


def _file(path):
    return base64.b64encode(path.read_bytes()) if path.is_file() else False


def load_items(env):
    Item = env["sameh.profile.item"].with_context(active_test=False)
    for number, data in enumerate(json.loads((ROOT / "content" / "items.json").read_text(encoding="utf-8")), 1):
        if Item.search_count([("url", "=", data["url"])], limit=1):
            continue
        item = Item.create({
            "name": data["name"], "text": data["en"], "url": data["url"], "sequence": number * 10,
            "picture": _file(IMAGES / "sites" / (data["picture"] + ".webp")),
            "case_study_id": env["sameh.case.study"].search([("slug", "=", data.get("work", "-"))], limit=1).id,
        })
        if _arabic(env):
            item.update_field_translations("text", {ARABIC: data["ar"]})
            item.update_field_translations("name", {ARABIC: data.get("name_ar", data["name"])})


def load_clients(env):
    """The client list of the projects gets logos and sectors; what the owner wrote there stays."""
    Client = env["sameh.work.client"]
    for number, data in enumerate(json.loads((ROOT / "content" / "clients.json").read_text(encoding="utf-8")), 1):
        work = env["sameh.case.study"].with_context(active_test=False).search([("slug", "=", data.get("work", "-"))], limit=1)
        client = work.client_id or Client.search([("name", "=ilike", data["name"])], limit=1) or Client.create({"name": data["name"]})
        vals = {"sequence": number * 10, "wall_show": True, "text": client.text or data.get("en")}
        if not client.logo and data.get("logo"):
            vals.update(logo=_file(IMAGES / "logos" / (data["logo"] + ".webp")), logo_color=data["color"])
        client.write(vals)
        if _arabic(env):
            if data.get("ar"):
                client.update_field_translations("text", {ARABIC: data["ar"]})
            if data.get("name_ar"):
                client.update_field_translations("name", {ARABIC: data["name_ar"]})


def load_offers(env):
    Offer = env["sameh.profile.offer"]
    if Offer.search_count([], limit=1):
        return
    for number, data in enumerate(json.loads((ROOT / "content" / "offers.json").read_text(encoding="utf-8")), 1):
        offer = Offer.create({
            "name": data["en"][0], "text": data["en"][1], "sequence": number * 10,
            "service_id": env["sameh.service"].search([("slug", "=", data.get("service", "-"))], limit=1).id,
        })
        if _arabic(env):
            offer.update_field_translations("name", {ARABIC: data["ar"][0]})
            offer.update_field_translations("text", {ARABIC: data["ar"][1]})


def load_page(env):
    Page = env["sameh.page"].with_context(active_test=False)
    if Page.search_count([("slug", "=", "profile")], limit=1):
        return
    page = Page.create({"slug": "profile", "is_published": True, **{name: pair[0] for name, pair in PAGE.items()}})
    if _arabic(env):
        for name, pair in PAGE.items():
            page.update_field_translations(name, {ARABIC: pair[1]})


def setup_menus(env):
    """Profile takes the place of Work in the bar and holds Work and About."""
    Menu = env["website.menu"]
    arabic = _arabic(env)
    trees = [(env.ref("website.main_menu", raise_if_not_found=False), False)]
    trees += [(website.menu_id, website.id) for website in env["website"].search([])]
    for root, website_id in trees:
        if not root or Menu.search_count([("id", "child_of", root.id), ("url", "=like", "/profile%")], limit=1):
            continue
        moved = Menu.search([("parent_id", "=", root.id), ("url", "in", MOVED), ("child_id", "=", False)])
        profile = Menu.create({"name": MENU["en"], "url": "/profile", "parent_id": root.id, "website_id": website_id,
                               "sequence": moved[:1].sequence or 30})
        if arabic:
            profile.update_field_translations("name", {ARABIC: MENU["ar"]})
        for number, (english, text, url) in enumerate(CHILDREN):
            child = Menu.create({"name": english, "url": url, "parent_id": profile.id, "website_id": website_id, "sequence": number})
            if arabic:
                child.update_field_translations("name", {ARABIC: text})
        for number, menu in enumerate(moved.sorted(lambda menu: MOVED.index(menu.url)), 10):
            menu.write({"parent_id": profile.id, "sequence": number})
