{
    "name": "Sameh Projects",
    "summary": "Projects shown as live websites on the home and work pages, with a backend app to add and order them",
    "version": "19.0.2.2.0",
    "category": "Website/Website",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["sameh_seo", "sameh_theme"],
    "data": [
        "security/ir.model.access.csv",
        "security/security.xml",
        "views/case_study_views.xml",
        "views/crm_lead_views.xml",
        "views/templates.xml",
        "data/first_images.xml",
        "data/cron.xml",
    ],
    "assets": {
        "web.assets_frontend": ["sameh_work/static/src/css/work.css", "sameh_work/static/src/js/live_preview.js"],
    },
    "application": True,
    "installable": True,
}
