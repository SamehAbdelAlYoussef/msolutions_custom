{
    "name": "Client Testimonials",
    "summary": "Collect client reviews by private link, approve them, show them as a slider",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "author": "Sameh Abdelaal",
    "website": "https://sameh.ink",
    "license": "LGPL-3",
    "depends": ["website"],
    "data": [
        "security/ir.model.access.csv",
        "security/security.xml",
        "views/templates.xml",
        "views/snippets.xml",
        "views/testimonial_views.xml",
        "data/sample_testimonials.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "sameh_testimonials/static/src/css/testimonials.css",
            "sameh_testimonials/static/src/interactions/testimonials.js",
        ],
        "web.assets_backend": [
            "sameh_testimonials/static/src/css/testimonials.css",
        ],
    },
    "installable": True,
}
