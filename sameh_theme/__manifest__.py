{
    "name": "Sameh Website Theme",
    "summary": "Home page and look for sameh.ink, on Odoo's standard header, menu and editor",
    "version": "19.0.7.0.0",
    "category": "Website/Theme",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["website", "sameh_loader", "sameh_testimonials", "sameh_content"],
    "data": [
        "views/head.xml",
        "views/home.xml",
        "views/footer.xml",
        "data/website_page.xml",
    ],
    "assets": {
        "web._assets_primary_variables": [
            ("after", "website/static/src/scss/primary_variables.scss", "sameh_theme/static/src/scss/primary_variables.scss"),
        ],
        "web.assets_frontend": [
            "sameh_theme/static/src/css/fonts.css",
            "sameh_theme/static/src/css/home.css",
            "sameh_theme/static/src/css/pages.css",
            "sameh_theme/static/src/css/mobile.css",
            "sameh_theme/static/src/css/wait.css",
            "sameh_theme/static/src/css/speed.css",
            "sameh_theme/static/src/interactions/map.js",
        ],
    },
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "installable": True,
}
