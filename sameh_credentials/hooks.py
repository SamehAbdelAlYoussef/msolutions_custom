# Services each certificate supports, by slug. Only set at installation.
SERVICES = {
    "claude_code": ["ai-solutions", "custom-software"],
    "agent_skills": ["ai-solutions"],
    "claude_api": ["ai-solutions"],
    "mcp": ["ai-solutions", "odoo-integration"],
}


def post_init_hook(env):
    for name, slugs in SERVICES.items():
        record = env.ref("sameh_credentials.credential_%s" % name, raise_if_not_found=False)
        if record and not record.service_ids:
            record.service_ids = env["sameh.service"].search([("slug", "in", slugs)])
