{
    "name": "Sameh Dark and Light Mode",
    "summary": "The website follows the visitor's device, with a switch in the header and a default in the settings",
    "version": "19.0.1.1.0",
    "category": "Website/Website",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["sameh_theme"],
    "data": [
        "views/templates.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            # Odoo's own parts first: the theme's rules must still win over them.
            ("before", "sameh_theme/static/src/css/home.css", "sameh_mode/static/src/css/light_odoo.css"),
            "sameh_mode/static/src/css/mode.css",
            "sameh_mode/static/src/css/forms.css",
        ],
    },
    "installable": True,
}
