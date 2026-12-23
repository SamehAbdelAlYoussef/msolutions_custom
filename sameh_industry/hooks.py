"""First content, once, at installation. Everything created here belongs to the
owner afterwards: an update only makes the changes listed in corrections.json,
and only where the loaded text is still there."""
import base64
import json
import logging
from pathlib import Path

from odoo.addons.sameh_content.hooks import ARABIC, SOURCE, _Loader, blocks_to_html

_logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
IMAGES = ROOT / "static" / "src" / "img"
MENU_NAME = {"en": "Industries", "ar": "القطاعات"}


def post_init_hook(env):
    load_industries(env)
    fill_service_menu_texts(env)
    # Pictures live in attachments: Odoo does not compute them for older records.
    for model in ("sameh.service", "sameh.industry"):
        env[model].with_context(active_test=False).search([])._compute_image_menu()
    setup_menus(env)
    # Odoo keeps the sitemap for 12 hours, let it list the new pages now.
    env["ir.attachment"].sudo().search([("type", "=", "binary"), ("url", "=like", "/sitemap-%.xml")]).unlink()


def uninstall_hook(env):
    """The pages disappear with the module, so their menus must go too."""
    env["website.menu"].search([("url", "=", "/industries")]).unlink()


class _IndustryLoader(_Loader):
    """The loader of sameh_content, which also finds an industry by its address."""

    def known(self, kind, key):
        if kind != "industry":
            return super().known(kind, key)
        record = self.env["sameh.industry"].with_context(active_test=False).search([("slug", "=", key)], limit=1)
        return bool(record), record


def correct_industries(env, corrections=None):
    """Changes of the texts for databases that have them already."""
    if corrections is None:
        corrections = _read(ROOT / "corrections.json")
    return _IndustryLoader(env, CONTENT).correct_texts(corrections)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_industries(env):
    """Create the industry pages that do not exist yet, and the texts of the list."""
    loader = _Loader(env, CONTENT)  # links, Arabic and headings as in sameh_content
    env = loader.env
    Industry = env["sameh.industry"].with_context(active_test=False)
    for path in sorted((CONTENT / "industries").glob("*.json")):
        data = _read(path)
        key = data["key"]
        if Industry.search_count([("slug", "=", key)], limit=1):
            continue
        texts = {
            "name": data["name"], "h1": data["h1"], "summary": data["summary"], "menu_text": data["menu_text"],
            "cta_text": data["cta"], "image_alt": data["alt"], "focus_keyword": data.get("focus"),
            "website_meta_title": data.get("meta_title"), "website_meta_description": data.get("meta_description"),
        }
        image = IMAGES / (key + ".webp")
        industry = Industry.create({
            "slug": key, "sequence": data["sequence"], "icon": data["icon"], "is_published": data["published"],
            "search_intent": "commercial",
            **{name: pair["en"] for name, pair in texts.items() if pair and pair["en"]},
            "image_1920": base64.b64encode(image.read_bytes()) if image.is_file() else False,
            "service_ids": [(6, 0, env["sameh.service"].search([("slug", "in", data["services"])]).ids)],
            "case_study_ids": [(6, 0, env["sameh.case.study"].search([("slug", "in", data["work"])]).ids)],
        })
        loader.translate(industry, texts)
        for name in ("problems", "coverage", "blocks"):
            loader.write_html(industry, "body" if name == "blocks" else name, blocks_to_html(data[name], "en"),
                              blocks_to_html(data[name], "ar"), "industry %s %s" % (key, name))
        for number, item in enumerate(data["faq"], 1):
            question = env["sameh.service.faq"].create({
                "industry_id": industry.id, "sequence": number * 10, "name": item["q"]["en"],
                "answer": "<p>%s</p>" % item["a"]["en"]})
            loader.translate(question, {"name": item["q"]})
            block = [{"tag": "p", **item["a"]}]
            loader.write_html(question, "answer", blocks_to_html(block, "en"), blocks_to_html(block, "ar"), "faq " + key)
    Page = env["sameh.page"].with_context(active_test=False)
    if not Page.search_count([("slug", "=", "industries-index")], limit=1):
        data = _read(CONTENT / "index.json")
        texts = {"name": data["name"], "h1": data["h1"], "summary": data["summary"],
                 "website_meta_title": data["meta_title"], "website_meta_description": data["meta_description"]}
        page = Page.create({"slug": "industries-index", "sequence": 45, **{name: pair["en"] for name, pair in texts.items()}})
        loader.translate(page, texts)
        loader.write_html(page, "body", blocks_to_html(data["blocks"], "en"), blocks_to_html(data["blocks"], "ar"), "industries index")


def fill_service_menu_texts(env):
    """A short line for the known services, where the owner wrote none."""
    arabic = ARABIC in dict(env["res.lang"].get_installed())
    for slug, pair in _read(CONTENT / "service_menu.json").items():
        service = env["sameh.service"].with_context(lang=SOURCE, active_test=False).search([("slug", "=", slug)], limit=1)
        if service and not service.menu_text:
            service.menu_text = pair["en"]
            if arabic:
                service.update_field_translations("menu_text", {ARABIC: pair["ar"]})


def setup_menus(env):
    """Turn the existing Services menu of every website into a picture panel and
    put Industries right after it. Names, order and other menus do not change."""
    Menu = env["website.menu"].with_context(lang=SOURCE)
    arabic = ARABIC in dict(env["res.lang"].get_installed())
    # The default menu is the model for websites created later.
    trees = [(env.ref("website.main_menu", raise_if_not_found=False), False)]
    trees += [(website.menu_id, website.id) for website in env["website"].search([])]
    for root, website_id in trees:
        if not root:
            continue
        siblings = Menu.search([("parent_id", "=", root.id)])
        services = siblings.filtered(lambda menu: menu.url == "/services" and not menu.is_mega_menu and not menu.child_id)[:1]
        if services and not services.sameh_dynamic:
            services.sameh_dynamic = "services"
        if not services:
            _logger.info("sameh_industry: no plain /services menu under %s, set the picture panel by hand", root.display_name)
        if Menu.search_count([("id", "child_of", root.id), ("url", "=", "/industries")], limit=1):
            continue
        industries = Menu.create({
            "name": MENU_NAME["en"], "url": "/industries", "parent_id": root.id, "website_id": website_id,
            "sameh_dynamic": "industries", "sequence": services.sequence if services else 25})
        if arabic:
            industries.update_field_translations("name", {ARABIC: MENU_NAME["ar"]})
        if services:
            order = list(siblings)
            order.insert(order.index(services) + 1, industries)
            for number, menu in enumerate(order):
                menu.sequence = number * 10
