# -*- coding: utf-8 -*-
{
    "name": "Manager Solutions — Website Theme",
    "summary": "Arabic-first landing page and brand theme for Manager Solutions",
    "description": """
Bespoke website theme for Manager Solutions (msolutions-eg.com):
a distinctive Arabic/RTL landing page, a redesigned navbar and footer built by
*inheriting* the standard website templates (never replacing them, so the
website editor keeps working), self-hosted fonts, and SEO metadata.
""",
    "version": "19.0.2.0.1",
    "category": "Theme/Corporate",
    "sequence": 100,
    "author": "Manager Solutions",
    "website": "https://msolutions-eg.com",
    "license": "LGPL-3",
    "depends": ["website", "msolutions_saas"],
    "data": [
        "data/website_menu.xml",
        "views/footer.xml",
        "views/homepage.xml",
    ],
    "images": [
        "static/description/ms_poster.webp",
        "static/description/ms_screenshot.webp",
    ],
    "assets": {
        "web._assets_primary_variables": [
            ("after", "website/static/src/scss/primary_variables.scss", "msolutions_theme/static/src/scss/primary_variables.scss"),
        ],
        "web.assets_frontend": [
            "msolutions_theme/static/src/scss/fonts.scss",
            "msolutions_theme/static/src/scss/theme.scss",
            "msolutions_theme/static/src/scss/journey.scss",
            "msolutions_theme/static/src/js/hero_reveal.js",
            "msolutions_theme/static/src/interactions/journey.js",
            "msolutions_theme/static/src/interactions/homepage.js",
        ],
        # Loaded on demand by interactions/journey.js, on the homepage only.
        "msolutions_theme.assets_journey": [
            "msolutions_theme/static/lib/three/three.custom.min.js",
            "msolutions_theme/static/lib/gsap/gsap.min.js",
            "msolutions_theme/static/src/journey/props.js",
            "msolutions_theme/static/src/journey/world.js",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
