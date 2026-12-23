{
    "name": "Sameh Industries and Mega Menu",
    "summary": "Industry pages, and header menus that show services and industries with their pictures",
    "version": "19.0.1.2.0",
    "description": "See README.md.",
    "category": "Website/Website",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["sameh_seo", "sameh_theme"],
    "data": [
        "security/ir.model.access.csv",
        "security/security.xml",
        "views/industry_views.xml",
        "views/service_views.xml",
        "views/website_menu_views.xml",
        "views/templates_menu.xml",
        "views/templates_pages.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "sameh_industry/static/src/css/menu.css",
            "sameh_industry/static/src/css/industry.css",
            "sameh_industry/static/src/js/panel_menu.js",
        ],
        "website.assets_editor": [
            "sameh_industry/static/src/js/new_content.js",
        ],
    },
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "installable": True,
}
