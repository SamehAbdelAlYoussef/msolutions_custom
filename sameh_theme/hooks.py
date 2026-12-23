import base64
import logging

from odoo.tools.misc import file_open

_logger = logging.getLogger(__name__)

BEFORE = "/home-before"
# Odoo's own header options, the same switches as in the website editor.
HEADER_ON = ["website.option_header_brand_name", "website.header_language_selector_code", "website.header_language_selector_no_text"]
HEADER_OFF = [
    "website.option_header_brand_logo",
    "website.header_search_box",
    "website.header_text_element",
    "website.header_social_links",
]


LINKEDIN = "https://www.linkedin.com/in/sameh-abdel-al-085a9333a"
BRAND = {"en": "Sameh Abdelaal", "ar": "سامح عبدالعال"}


def _take_home(env, website):
    """Serve the new page at "/" itself, so search engines see one address.

    The page that was there is kept, unpublished, at /home-before.
    """
    Page = env["website.page"].with_context(website_id=website.id)
    page = env.ref("sameh_theme.page_home")
    for old in Page.search([("url", "=", "/"), ("website_id", "=", website.id), ("id", "!=", page.id)]):
        old.write({"url": BEFORE, "is_published": False})
        env["website.menu"].search([("url", "=", old.url)]).url = "/"
    page.write({"website_id": website.id})
    page.write({"url": "/"})


def post_init_hook(env):
    """Put the new home page at "/" of the first website and set the header.

    A homepage somebody already chose in the settings is left alone.
    """
    website = env["website"].search([], limit=1)
    if not website:
        return
    if website.homepage_url:
        _logger.info("sameh_theme: homepage already set to %s, left as is", website.homepage_url)
        return
    _take_home(env, website)
    set_logo(env, website)
    website.social_linkedin = website.social_linkedin or LINKEDIN
    View = env["ir.ui.view"].with_context(active_test=False, website_id=website.id)
    # Off first: the text brand only fits once the logo is out.
    for keys, active in ((HEADER_OFF, False), (HEADER_ON, True)):
        for key in keys:
            View.search([("key", "=", key), ("website_id", "in", (False, website.id))], limit=1, order="website_id").active = active
    # The text brand is stored as "My Website" until somebody edits it.
    brand = View.search([("key", "=", HEADER_ON[0]), ("website_id", "=", website.id)], limit=1)
    terms = brand and brand.get_field_translations("arch_db")[0] or []
    source = next((t["source"] for t in terms if t["source"] == "My Website"), None)
    if source:
        brand.update_field_translations("arch_db", {
            code: {source: BRAND["ar" if code.startswith("ar") else "en"]}
            for code, _name in env["res.lang"].get_installed()
        })


def set_logo(env, website):
    """The mark as logo and as the icon of the browser tab."""
    with file_open("sameh_theme/static/src/img/logo-icon.png", "rb") as picture:
        data = base64.b64encode(picture.read())
    website.write({"logo": data, "favicon": data})


def uninstall_hook(env):
    env.ref("sameh_theme.page_home").url = "/home"
    for old in env["website.page"].search([("url", "=", BEFORE)]):
        old.write({"url": "/", "is_published": True})
