{
    "name": "Sameh AI",
    "summary": "AI Studio for articles, pages, projects, offers and pictures, and a sales assistant for visitors, with Gemini, Claude or DeepSeek",
    "version": "19.0.2.3.0",
    "category": "Website/Website",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["sameh_seo", "website_crm"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_cron.xml",
        "data/article_plan.xml",
        "data/models.xml",
        "data/greetings.xml",
        "views/suggestion_views.xml",
        "views/reviewed_views.xml",
        "views/backend_views.xml",
        "views/studio_views.xml",
        "views/res_config_settings_views.xml",
        "views/templates.xml",
        "views/privacy_templates.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "sameh_ai/static/src/js/loader.js",
        ],
        # Loaded by loader.js after the page, so it costs the first view nothing.
        "sameh_ai.assets_assistant": [
            "sameh_ai/static/src/scss/assistant.scss",
            "sameh_ai/static/src/js/assistant.js",
        ],
    },
    "installable": True,
}
