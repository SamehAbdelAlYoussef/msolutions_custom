import json
from datetime import timedelta

from lxml import html as lxml_html

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import file_open

from .knowledge import html_lines, tokens

MIN_WORDS = 300
OVERLAP = 0.7


def _object(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


TEXT = {"type": "string"}
PAIR = _object({"en": TEXT, "ar": TEXT})

TYPES = [
    ("gap", "Content gap"), ("new_article", "New article"), ("new_service_page", "New service page"),
    ("cluster", "Topic cluster"), ("internal_link", "Internal link"), ("outdated", "Outdated"),
    ("overlap", "Overlap"), ("page_improvement", "Page improvement"),
]
IDEAS_SCHEMA = _object({"suggestions": {"type": "array", "items": _object({
    "type": {"type": "string", "enum": [key for key, _label in TYPES]},
    "title": TEXT, "detail": TEXT, "focus_keyword": TEXT,
    "page_id": {"type": "integer", "description": "id of the page it is about, or 0"},
})}})
ADVICE_SCHEMA = _object({"advice": TEXT})


class SamehAiSuggestion(models.Model):
    _name = "sameh.ai.suggestion"
    _description = "Content Suggestion"
    _order = "state desc, id desc"

    name = fields.Char("Subject", required=True)
    type = fields.Selection(TYPES, required=True, index=True)
    state = fields.Selection([
        ("new", "To Review"), ("accepted", "Accepted"), ("dismissed", "Dismissed"),
    ], default="new", required=True, readonly=True, index=True)
    source = fields.Selection([("rule", "Automatic check"), ("model", "AI"), ("plan", "Article plan")], default="rule", required=True, readonly=True)
    website_id = fields.Many2one("website", required=True, ondelete="cascade", readonly=True)
    detail = fields.Text("Explanation")
    advice = fields.Text("AI Advice", readonly=True)
    focus_keyword = fields.Char("Search Phrase")
    page_url = fields.Char("Page", readonly=True)
    res_model = fields.Char(readonly=True)
    res_id = fields.Integer(readonly=True)
    fingerprint = fields.Char(readonly=True, index=True, copy=False)

    _fingerprint_uniq = models.UniqueIndex("(website_id, fingerprint) WHERE fingerprint IS NOT NULL")

    @api.model
    def _website(self):
        return self.env["website"].get_current_website()

    @api.model
    def _check_designer(self):
        if not self.env.su:
            self.env["sameh.ai.suggestion"].check_access("create")

    # ------------------------------------------------------------------
    # Checks that need no AI
    # ------------------------------------------------------------------

    @api.model
    def _pages(self, website):
        """Published pages as plain data, with their text in every language."""
        Chunk = self.env["sameh.ai.chunk"].sudo()
        default = website.default_lang_id.code
        langs = [default] + [lang.code for lang in website.language_ids if lang.code != default]
        pages = {}
        for model in ("sameh.service", "sameh.case.study", "sameh.country.page", "sameh.industry", "blog.post", "website.page"):
            for lang in langs:
                for record in Chunk._visible(website, lang, model):
                    title, intro, html = Chunk._record_html(record)
                    page = pages.setdefault((model, record.id), {
                        "model": model, "id": record.id, "title": title, "intro": intro,
                        "url": record.url if model == "website.page" else record.website_url, "text": {}, "html": html,
                    })
                    if lang.startswith("ar"):
                        page["title_ar"] = title
                    page["text"][lang] = " ".join([intro, *html_lines(html)]).strip()
                    if lang == default:
                        meta = record.sudo()
                        page["meta"] = bool(meta.website_meta_title and meta.website_meta_description)
                        page["keyword"] = "focus_keyword" in meta and meta.focus_keyword or ""
                        page["intent"] = "search_intent" in meta and meta.search_intent or ""
        return list(pages.values())

    @api.model
    def _run_rules(self, website):
        found = []

        def add(kind, rule, page, name, detail, extra=""):
            found.append({
                "type": kind, "name": name, "detail": detail, "source": "rule", "website_id": website.id,
                "page_url": page["url"], "res_model": page["model"], "res_id": page["id"], "focus_keyword": page["keyword"],
                "fingerprint": "rule:%s:%s:%s%s" % (rule, page["model"], page["id"], extra),
            })

        pages = self._pages(website)
        default = website.default_lang_id.code
        stale_days = self.env["sameh.ai.provider"]._get("stale_days")
        limit = fields.Date.today() - timedelta(days=stale_days)
        domain = website.domain and website.domain.rstrip("/")
        for page in pages:
            title, text, article = page["title"], page["text"][default], page["model"] in ("blog.post", "sameh.service", "sameh.country.page", "sameh.industry")
            if not page["meta"]:
                add("page_improvement", "meta", page, _("Search title or description is missing: %s", title),
                    _("Fill in the title and description in Optimize SEO. They are what people read in the search results."))
            for lang in website.language_ids:
                if lang.code != default and text and page["text"].get(lang.code) == text:
                    add("page_improvement", "lang", page, _("Not translated to %(language)s: %(page)s", language=lang.name, page=title),
                        _("The page shows the text of the default language to these visitors."), ":" + lang.code)
            if not article:
                continue
            if len(text.split()) < MIN_WORDS:
                add("page_improvement", "thin", page, _("Short page: %s", title),
                    _("Only %(count)s words. Check that it answers the questions of a client. Length alone is not a goal.", count=len(text.split())))
            links = [a.get("href") or "" for a in lxml_html.fragment_fromstring(page["html"] or "", create_parent="div").iter("a")]
            if not any((link.startswith("/") and not link.startswith("//")) or (domain and link.startswith(domain)) for link in links):
                add("internal_link", "links", page, _("No links to other pages: %s", title),
                    _("Link to the related service, case study or article inside the text."))
        posts = self.env["blog.post"].browse(page["id"] for page in pages if page["model"] == "blog.post")
        by_key = {(page["model"], page["id"]): page for page in pages}
        for post in posts:
            page = by_key["blog.post", post.id]
            date = post.last_reviewed_date or (post.post_date or post.create_date).date()
            if date < limit:
                add("outdated", "stale", page, _("Not reviewed since %(date)s: %(page)s", date=date, page=page["title"]),
                    _("Check versions, steps and links, then set the review date."))
            if not post.pillar_post_id and not post.cluster_post_ids:
                add("cluster", "cluster", page, _("Article outside any topic: %s", page["title"]),
                    _("Choose its main guide, or make it a guide with supporting articles."))
        for page in pages:
            if page["model"] == "sameh.service" and not posts.filtered(lambda post: page["id"] in post.related_service_ids.ids):
                add("gap", "service", page, _("No article supports the service: %s", page["title"]),
                    _("Write an article that answers a common question of clients who need this service."))
        words = [(page, set(tokens("%s %s" % (page["title"], page["keyword"])))) for page in pages if page["model"] in ("blog.post", "sameh.service", "sameh.country.page", "sameh.industry")]
        for index, (page, mine) in enumerate(words):
            for other, theirs in words[index + 1:]:
                same = page["keyword"] and tokens(page["keyword"]) == tokens(other["keyword"])
                if same or (len(mine & theirs) > 2 and len(mine & theirs) / len(mine | theirs) >= OVERLAP):
                    add("overlap", "overlap", page, _("Two pages for the same search: %(one)s / %(two)s", one=page["title"], two=other["title"]),
                        _("Give each page its own subject, or join them and redirect one address. The other page: %s", other["url"]),
                        ":%s:%s" % (other["model"], other["id"]))
        return found

    @api.model
    def _store(self, website, values, close_missing=False):
        existing = {s.fingerprint: s for s in self.search([("website_id", "=", website.id), ("fingerprint", "!=", False)])}
        wanted = {vals["fingerprint"]: vals for vals in values}
        if close_missing:  # solved problems leave the list, decisions stay
            self.browse([s.id for key, s in existing.items()
                         if s.source == "rule" and s.state == "new" and key not in wanted]).unlink()
        return self.create([vals for key, vals in wanted.items() if key not in existing])

    def action_run_checks(self):
        self._check_designer()
        website = self._website()
        self._store(website, self._run_rules(website), close_missing=True)
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    # ------------------------------------------------------------------
    # Suggestions of the model
    # ------------------------------------------------------------------

    @api.model
    def _ask(self, purpose, task, data, schema, **options):
        return self.env["sameh.ai.provider"]._generate_json(purpose, task, schema, data, **options)

    @api.model
    def _page_list(self, website):
        """Numbered list for the prompt, and the pages behind the numbers."""
        pages = dict(enumerate(self._pages(website), 1))
        kinds = {"sameh.service": "service", "sameh.case.study": "case study", "sameh.country.page": "country page", "sameh.industry": "industry page", "blog.post": "article", "website.page": "page"}
        return pages, [{
            "id": number, "kind": kinds[page["model"]], "title": page["title"], "search_phrase": page["keyword"],
            "intent": page["intent"], "summary": (page["intro"] or page["text"][website.default_lang_id.code])[:300],
        } for number, page in pages.items()]

    @api.model
    def _load_article_plan(self):
        """Researched article ideas. Each comes once: an accepted or dismissed one does not come back."""
        with file_open("sameh_ai/data/article_plan.json") as file:
            ideas = json.load(file)
        website = self._website()
        known = set(self.search([("website_id", "=", website.id), ("source", "=", "plan")]).mapped("fingerprint"))
        self.create([
            {**idea, "source": "plan", "website_id": website.id} for idea in ideas if idea["fingerprint"] not in known])

    def action_ask_ideas(self):
        self._check_designer()
        website = self._website()
        pages, listing = self._page_list(website)
        known = self.search([("website_id", "=", website.id)], limit=100).mapped("name")
        result = self._ask(
            "ideas",
            "Study the published pages and suggest at most 12 improvements that help a possible client find or trust these services: "
            "missing answers to client questions, new articles, new service pages for work that is really done, topic clusters, "
            "internal links, outdated or overlapping pages, improvements to a page. Explain each in two or three sentences "
            "with the client question it answers. Do not repeat the subjects in already_suggested.",
            {"pages": listing, "already_suggested": known}, IDEAS_SCHEMA, max_tokens=8000, think=True, timeout=90)
        allowed = set(dict(TYPES))
        values = []
        for item in result.get("suggestions") or []:
            title = isinstance(item, dict) and " ".join(str(item.get("title") or "").split())[:200]
            if not title or item.get("type") not in allowed:
                continue
            page = pages.get(item.get("page_id")) or {}
            values.append({
                "type": item["type"], "name": title, "detail": str(item.get("detail") or ""), "source": "model",
                "focus_keyword": str(item.get("focus_keyword") or "")[:200], "website_id": website.id,
                "page_url": page.get("url"), "res_model": page.get("model"), "res_id": page.get("id"),
                "fingerprint": "model:%s:%s" % (item["type"], " ".join(sorted(set(tokens(title))))),
            })
        self._store(website, values[:12])
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def action_ask_advice(self):
        """Concrete wording for one existing page."""
        self.ensure_one()
        self._check_designer()
        page = next((page for page in self._pages(self.website_id)
                     if (page["model"], page["id"]) == (self.res_model, self.res_id)), None)
        if not page:
            raise UserError(_("This suggestion is not about a published page."))
        self.advice = str(self._ask(
            "advice", "Give concrete advice for this one page and this one problem: what to change, add or remove, with proposed wording. "
                      "Plain text with short lines. Mark every statement that the owner must confirm.",
            {"problem": self.name, "explanation": self.detail or "", "page_title": page["title"], "page_text": page["text"]},
            ADVICE_SCHEMA, max_tokens=6000, think=True, timeout=90).get("advice") or "")

    def action_write_draft(self):
        """Hand the subject over to AI Studio, where the draft is written and reviewed."""
        self.ensure_one()
        self._check_designer()
        kind = "sameh.service" if self.type == "new_service_page" else "blog.post"
        item = self.env["sameh.ai.studio"].create({
            "kind": kind, "website_id": self.website_id.id, "image_ratio": "16:9" if kind == "blog.post" else "3:2",
            "request": "\n".join(filter(None, (
                self.name, self.detail, self.focus_keyword and _("Search phrase: %s", self.focus_keyword)))),
        })
        self.state = "accepted"
        return item._action_form()

    def action_accept(self):
        self._check_designer()
        self.filtered(lambda s: s.state == "new").state = "accepted"

    def action_dismiss(self):
        self.filtered(lambda s: s.state == "new").state = "dismissed"

    def action_reopen(self):
        self.state = "new"

    def action_open(self):
        self.ensure_one()
        return {"type": "ir.actions.act_url", "url": self.page_url or "/", "target": "new"}
