{
    "name": "Sameh Login and Sign-up Look",
    "summary": "Look of Odoo's own login, sign-up, password reset and two-factor pages",
    "version": "19.0.1.0.0",
    "category": "Website/Theme",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["website", "auth_signup", "sameh_theme"],
    "data": ["views/login_templates.xml"],
    "assets": {
        "web.assets_frontend": ["sameh_auth/static/src/css/auth.css"],
    },
    "installable": True,
}
