import json

from odoo import SUPERUSER_ID, api

OLD_YEARS = "Three years on Odoo, versions 16 to 20, with clients"
NEW_YEARS = "Works with Odoo versions 16 to 20, with clients"


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    _settings(env)
    _drafts(env)


def _settings(env):
    """One provider for everything: the first of the old order that has a key."""
    parameters = env["ir.config_parameter"].sudo()
    old = [parameters.get_param("sameh_ai." + name) or "" for name in ("chat_provider", "content_provider")]
    order = [name for value in old for name in value.split(",") if name]
    order += [name for name in ("gemini", "deepseek") if name not in order]
    chosen = next((name for name in order if parameters.get_param("sameh_ai.%s_api_key" % name)), order[0])
    parameters.set_param("sameh_ai.mode", "one")
    parameters.set_param("sameh_ai.provider", chosen)
    facts = parameters.get_param("sameh_ai.known_facts")
    if facts:
        parameters.set_param("sameh_ai.known_facts", facts.replace(OLD_YEARS, NEW_YEARS).replace("Three years on Odoo", "Works with Odoo"))
    names = ["chat_provider", "content_provider"] + [
        "%s_price_%s" % (provider, kind) for provider in ("gemini", "deepseek") for kind in ("input", "output")]
    parameters.search([("key", "in", ["sameh_ai." + name for name in names])]).unlink()


def _drafts(env):
    """Article drafts that wait for review move from the suggestions to AI Studio."""
    cr = env.cr
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'sameh_ai_suggestion' AND column_name = 'draft'")
    if not cr.fetchone():
        return
    cr.execute("SELECT name, website_id, blog_id, draft, claims FROM sameh_ai_suggestion WHERE type = 'article_draft' AND state = 'new' AND draft IS NOT NULL")
    for name, website_id, blog_id, draft, claims in cr.fetchall():
        draft = json.loads(draft) if isinstance(draft, str) else draft
        draft["summary"] = draft.pop("subtitle", None) or draft.pop("teaser", None) or {"en": "", "ar": ""}
        draft.pop("teaser", None)
        draft["links"] = [{**link, "title_ar": link["title"]} for link in draft.get("links") or []]
        env["sameh.ai.studio"].create({
            "request": name, "kind": "blog.post", "website_id": website_id, "blog_id": blog_id, "draft": draft, "claims": claims, "state": "ready"})
    cr.execute("DELETE FROM sameh_ai_suggestion WHERE type = 'article_draft'")
