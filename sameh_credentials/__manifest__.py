{
    "name": "Certificates",
    "summary": "Certificates with a public verification page: home section, about page, block and structured data",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["sameh_seo", "sameh_theme"],
    "data": [
        "security/ir.model.access.csv",
        "security/security.xml",
        "views/templates.xml",
        "views/snippets.xml",
        "views/credential_views.xml",
        "data/credentials.xml",
    ],
    "assets": {
        "web.assets_frontend": ["sameh_credentials/static/src/css/credentials.css"],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
}
