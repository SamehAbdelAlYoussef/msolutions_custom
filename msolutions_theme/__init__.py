# -*- coding: utf-8 -*-
import base64
import logging

from . import models
from . import controllers

_logger = logging.getLogger(__name__)

# Brass "balance & measure" mark + wordmark. Kept as SVG so it stays crisp at
# any size and adds no raster weight.
BRAND_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 60" fill="none">
  <g stroke="#B5853A" stroke-width="2.6" stroke-linecap="round">
    <path d="M12 14 V46 M12 20 H40" fill="none"/>
    <path d="M12 20 l-6 11 h12 z" fill="#B5853A" stroke="none"/>
    <circle cx="40" cy="20" r="3.1" fill="#143A2C" stroke="none"/>
  </g>
  <text x="58" y="27" font-family="'IBM Plex Sans','Segoe UI',system-ui,sans-serif"
        font-size="22" font-weight="600" letter-spacing="0.2" fill="#143A2C">Manager</text>
  <text x="58" y="48" font-family="'IBM Plex Sans','Segoe UI',system-ui,sans-serif"
        font-size="16" font-weight="400" letter-spacing="3.6" fill="#B5853A">SOLUTIONS</text>
</svg>"""


def post_init_hook(env):
    """Configure the Manager Solutions site: Arabic/RTL default, brand identity.

    Every step is independent and guarded so a single failure never aborts the
    module install. Safe to re-run.
    """
    # 1) Arabic as the site language (RTL direction comes from the lang record).
    try:
        env["res.lang"]._activate_lang("ar_001")
        _logger.info("msolutions_theme: activated Arabic (ar_001)")
    except Exception as e:  # noqa: BLE001
        _logger.warning("msolutions_theme: could not activate ar_001: %s", e)

    # English stays available too (bilingual site, Arabic default).
    try:
        env["res.lang"]._activate_lang("en_US")
    except Exception as e:  # noqa: BLE001
        _logger.warning("msolutions_theme: could not activate en_US: %s", e)

    ar = env["res.lang"].search([("code", "=", "ar_001")], limit=1)
    en = env["res.lang"].search([("code", "=", "en_US")], limit=1)

    # 2) Make the site bilingual (Arabic + English), Arabic as default.
    for website in env["website"].search([]):
        try:
            for lang in (ar, en):
                if lang and lang not in website.language_ids:
                    website.language_ids = [(4, lang.id)]
            if ar:
                website.default_lang_id = ar.id
            website.name = "Manager Solutions"
        except Exception as e:  # noqa: BLE001
            _logger.warning("msolutions_theme: website config failed: %s", e)

    # 3) Company identity.
    try:
        company = env.company or env["res.company"].search([], limit=1)
        company.name = "Manager Solutions"
        company.logo = base64.b64encode(BRAND_SVG.encode("utf-8"))
        eg = env.ref("base.eg", raise_if_not_found=False)
        if eg:
            company.country_id = eg.id
    except Exception as e:  # noqa: BLE001
        _logger.warning("msolutions_theme: company config failed: %s", e)

    # 4) Page titles, menus and header, in both languages.
    try:
        setup_site_content(env)
    except Exception as e:  # noqa: BLE001
        _logger.warning("msolutions_theme: site content failed: %s", e)


_HOME_META = {
    "en_US": {
        "website_meta_title": "Official Odoo Partner in Egypt | Try Odoo free for 15 days",
        "website_meta_description": (
            "Create your own Odoo system in seconds and try it free for 15 days. Sales, stock, "
            "manufacturing, accounting and staff for every industry, with set-up and support."
        ),
    },
    "ar_001": {
        "website_meta_title": "شريك أودو الرسمي في مصر | جرّب أودو 15 يومًا مجانًا",
        "website_meta_description": (
            "أنشئ نظام أودو لشركتك في ثوانٍ وجرّبه 15 يومًا مجانًا: مبيعات ومخازن وتصنيع "
            "وحسابات وموظفون لكل الأنشطة، مع التطبيق والتدريب والدعم."
        ),
    },
}


def setup_site_content(env):
    """Homepage SEO in both languages, and the header that stays in view.

    Also run by the upgrade: websites keep their own copies of the menus, which
    the module's data files do not reach.
    """
    langs = set(env["res.lang"].search([]).mapped("code"))
    pages = env["website.page"].search([("url", "=", "/")])
    for lang, values in _HOME_META.items():
        if lang in langs:
            pages.with_context(lang=lang).write(values)
    for key, active in (
        ("website.header_visibility_standard", False),
        ("website.header_visibility_fixed", True),
    ):
        env["ir.ui.view"].with_context(active_test=False).search([("key", "=", key)]).active = active

    menus = env["website.menu"]
    root = env.ref("website.main_menu")
    for source in menus.search([("parent_id", "=", root.id), ("url", "=like", "/#ms-%")]):
        for website in env["website"].search([]):
            top = website.menu_id
            copy = menus.search([("parent_id", "=", top.id), ("url", "=", source.url)], limit=1)
            if not copy and top != root:
                copy = source.copy({"parent_id": top.id, "website_id": website.id})
            copy.sequence = source.sequence
            for lang in langs & {"en_US", "ar_001"}:
                copy.with_context(lang=lang).name = source.with_context(lang=lang).name
    urls = menus.search([("parent_id", "=", root.id)]).mapped("url")
    menus.search([("url", "=like", "/#ms-%"), ("url", "not in", urls)]).unlink()
