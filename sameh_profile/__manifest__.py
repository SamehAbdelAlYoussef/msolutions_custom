{
    "name": "Sameh Profile",
    "summary": "Websites built on Odoo, moving under the pointer, and the clients with their logos, on the home page and on /profile",
    "version": "19.0.1.1.0",
    "category": "Website/Website",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["sameh_work", "sameh_credentials", "sameh_testimonials"],
    "data": [
        "security/ir.model.access.csv",
        "security/security.xml",
        "views/profile_item_views.xml",
        "views/templates.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "sameh_profile/static/src/css/profile.css",
            "sameh_profile/static/src/js/profile.js",
        ],
    },
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "application": True,
    "installable": True,
}
