{
    "name": "Sameh Support Page",
    "summary": "Public support page that opens tickets in the OCA helpdesk",
    "version": "19.0.1.3.0",
    "category": "Website/Website",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "AGPL-3",
    "depends": ["helpdesk_mgmt", "website", "sameh_theme"],
    "data": [
        "security/helpdesk_access.xml",
        "data/helpdesk_data.xml",
        "views/helpdesk_views.xml",
        "views/support_templates.xml",
        "views/portal_templates.xml",
        "data/website_data.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "sameh_support/static/src/css/support.css",
            "sameh_support/static/src/interactions/support_form.js",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
}
