import json
import re

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL

from .conversation import YEARS
from .knowledge import html_lines
from .provider import ASPECT_RATIOS, SamehAiError
from .suggestion import PAIR, TEXT, _object

BLOCK_TAGS = ("h2", "h3", "p", "li")
# Words of a request that tell what the owner wants. The first match counts.
KIND_WORDS = [
    ("blog.post", r"\barticle|\bpost\b|\bblog|مقال|منشور|تدوينة|بلوج"),
    ("sameh.ad", r"\bads?\b|advert|\bbanner|\boffer|إعلان|اعلان|بانر"),
    ("sameh.case.study", r"\bproject|\bcase stud|مشروع|مشاريع"),
    ("sameh.industry", r"\bindustr|\bsector|قطاع|صناعة|اندستري|إندستري"),
    ("sameh.service", r"\bservice|خدمة|خدمات|سيرفيس"),
]
BLOCKS = {"type": "array", "items": _object({"tag": {"type": "string", "enum": list(BLOCK_TAGS)}, "en": TEXT, "ar": TEXT})}
PAIRS = {"type": "array", "items": PAIR}
LINES = {"type": "array", "items": TEXT}
ALWAYS = {"title": PAIR, "summary": PAIR, "image_prompt": TEXT, "image_alt": PAIR, "claims_to_confirm": LINES}
PAGE = {
    "meta_title": PAIR, "meta_description": PAIR, "focus_keyword": PAIR, "blocks": BLOCKS,
    "related_page_ids": {"type": "array", "items": {"type": "integer"}},
}
FAQ = {"faq": {"type": "array", "items": _object({"question": PAIR, "answer": PAIR})}}
REVIEW_SCHEMA = _object({"notes": LINES, "claims_to_confirm": LINES})
SCHEMAS = {
    "blog.post": {**ALWAYS, **PAGE},
    "sameh.service": {**ALWAYS, **PAGE, "name": PAIR, "button": PAIR},
    "sameh.industry": {**ALWAYS, **PAGE, "name": PAIR, "button": PAIR, "problems": PAIRS, "coverage": PAIRS},
    "sameh.case.study": {**ALWAYS, **PAGE, "name": PAIR, "button": PAIR},
    "sameh.ad": {**ALWAYS, "button": PAIR},
}
# Field of the record -> part of the draft.
META = {"website_meta_title": "meta_title", "website_meta_description": "meta_description", "focus_keyword": "focus_keyword"}
PAGE_FIELDS = {"name": "name", "h1": "title", "summary": "summary", "cta_text": "button", **META}
FIELDS = {
    "blog.post": {"name": "title", "subtitle": "summary", "teaser_manual": "summary", **META},
    "sameh.service": PAGE_FIELDS,
    "sameh.industry": PAGE_FIELDS,
    "sameh.case.study": PAGE_FIELDS,
    "sameh.ad": {"headline": "title", "text": "summary", "button_label": "button", "image_alt": "image_alt"},
}
HTML_FIELD = {"blog.post": "content", "sameh.service": "body", "sameh.industry": "body", "sameh.case.study": "body"}
# Pages whose review is kept here, because their module cannot be extended with a field.
HELD = ("sameh.industry", "sameh.case.study")
# An improvement keeps the search phrase and the button of the page, and the name of a service.
KEPT = ("focus_keyword", "cta_text")
RATIO = {"blog.post": "16:9"}

TASKS = {
    "blog.post": "Write one helpful article of 600 to 900 words. Lead with the answer.",
    "sameh.service": "Write one service page of 350 to 600 words: which problem it solves, what is included, how the work goes, what the client "
                     "prepares. name is the short name for menus (2 to 5 words), title the heading of the page, button the call to action (2 to 4 words).",
    "sameh.industry": "Write one industry page of 300 to 500 words about running this kind of business with Odoo. Do not say that there are clients in "
                      "this industry unless the known facts name one. problems: 4 to 6 common problems of this business, one sentence each. "
                      "coverage: 4 to 6 things that Odoo covers for it. name is the short name for menus, button the call to action (2 to 4 words).",
    "sameh.case.study": "Write one project page of 120 to 350 words: the client's situation, what was delivered, how it is used. The only facts are owner_request and "
                        "project_facts. page_title and page_description come from the client's own public site and say only what the client does. Never invent or "
                        "guess a result, number, saving, date, module, problem or client quote. If little is known, write a short page and name in "
                        "claims_to_confirm what the owner could add. name is the short project name, button the call to action (2 to 4 words).",
    "sameh.ad": "Write one website offer: title at most 60 characters that names a real need of the reader, summary of one or two sentences and at most "
                "160 characters, button of 2 to 4 words. No discount, free work, deadline, pressure or superlative.",
}
COMMON = (
    " Write everything in English (en) and the same in clear modern standard Arabic for business owners (ar). owner_request says what the owner wants, "
    "in Arabic or English: follow its subject and tone, but if it asks for something the known facts do not support, leave it out and name it in "
    "claims_to_confirm. summary is one or two sentences. image_prompt describes in English one fitting scene "
    "or object for a photo, without people's faces, text, logos or screens; image_alt says what that picture shows. In claims_to_confirm list, in the "
    "language of owner_request, every technical, legal or business statement that the owner must check before publication.")
PAGE_TASK = (
    " Each block is one heading, paragraph or list item in plain text without HTML or Markdown; en and ar of a block say the same. "
    "meta_title at most 60 characters, meta_description at most 155. related_page_ids are ids from pages that help the reader next.")
REVIEW_TASK = (
    "Another AI wrote the draft in the data. Check it like a strict editor: wrong or outdated statements about Odoo, tax rules or law, claims that the "
    "known facts and published texts do not support, promises, years of experience, unclear or empty sentences, differences between English and Arabic, "
    "and Arabic that sounds translated. notes: at most 8 concrete changes, each one sentence that says where and what, most important first; an empty "
    "list when nothing is wrong. claims_to_confirm: statements only the owner can check. Write both in the language of owner_request.")


def _pair(value):
    value = value if isinstance(value, dict) else {}
    return {lang: str(value.get(lang) or "").strip() for lang in ("en", "ar")}


def _lines(values):
    return [line for line in (" ".join(str(value).split()) for value in values) if line]


class SamehAiStudio(models.Model):
    _name = "sameh.ai.studio"
    _description = "AI Studio"
    _order = "id desc"

    name = fields.Char("Title", compute="_compute_name", store=True)
    request = fields.Text("What Do You Want?", required=True)
    kind = fields.Selection(selection="_selection_kind", string="Create", required=True, default="blog.post")
    state = fields.Selection([
        ("new", "Request"), ("ready", "To Review"), ("accepted", "Accepted"), ("discarded", "Discarded"),
    ], default="new", required=True, readonly=True, index=True)
    website_id = fields.Many2one(
        "website", required=True, ondelete="cascade", default=lambda self: self.env["website"].get_current_website())
    blog_id = fields.Many2one("blog.blog", "Blog", help="The first blog is used when empty.")
    service_id = fields.Many2one("sameh.service", "Offered Service")
    project_url = fields.Char("Client Website", help="Its public title and description are read. Nothing else is taken from it.")
    improve_ref = fields.Reference(selection="_selection_kind", string="Improve a Page Instead", help="Shows the old and the new text side by side.")

    draft = fields.Json(readonly=True)
    preview_en = fields.Html("English", compute="_compute_preview", sanitize=False)
    preview_ar = fields.Html("Arabic", compute="_compute_preview", sanitize=False)
    claims = fields.Text("Please Confirm", readonly=True)
    change_request = fields.Text("What Should Change?")
    review_notes = fields.Text("Second Opinion", readonly=True)
    can_write = fields.Boolean(compute="_compute_can")
    can_review = fields.Boolean(compute="_compute_can")

    image_prompt = fields.Text("What the Picture Shows", help="English works best.")
    image_ratio = fields.Selection([(ratio, ratio) for ratio in ASPECT_RATIOS], "Shape", default="16:9", required=True)
    image_alt_en = fields.Char("Description (English)", help="What the picture shows, for people who cannot see it.")
    image_alt_ar = fields.Char("Description (Arabic)")
    attachment_id = fields.Many2one("ir.attachment", readonly=True, ondelete="set null", copy=False)
    image = fields.Binary("Preview", related="attachment_id.datas")
    image_accepted = fields.Boolean("Picture Accepted", readonly=True, copy=False)
    can_draw = fields.Boolean(compute="_compute_can")

    # "Improve this": the page it is about, and its texts before the change.
    source_id = fields.Integer("Improved Page", readonly=True)
    original = fields.Json(readonly=True)
    old_en = fields.Html("English Now", compute="_compute_preview", sanitize=False)
    old_ar = fields.Html("Arabic Now", compute="_compute_preview", sanitize=False)
    source_published = fields.Boolean(compute="_compute_source")
    lost_note = fields.Char(compute="_compute_source")
    claims_checked = fields.Boolean("I checked the new text and the statements to confirm")

    result_id = fields.Integer("Created Page", readonly=True, copy=False)
    needs_review = fields.Boolean(readonly=True, copy=False)

    # ------------------------------------------------------------------
    # Kinds
    # ------------------------------------------------------------------

    @api.model
    def _selection_kind(self):
        kinds = [("blog.post", _("Article")), ("sameh.service", _("Service page")),
                 ("sameh.industry", _("Industry page")), ("sameh.case.study", _("Project")), ("sameh.ad", _("Website offer"))]
        return [(model, label) for model, label in kinds if model in self.env]

    @api.onchange("request")
    def _onchange_request(self):
        """ "make an ad for Odoo support" chooses the offer. The owner can change it."""
        if self.source_id:
            return
        available = dict(self._selection_kind())
        for model, words in KIND_WORDS:
            if model in available and re.search(words, self.request or "", re.I):
                self.kind = model
                self.image_ratio = RATIO.get(model, "3:2")
                break

    @api.onchange("kind")
    def _onchange_kind(self):
        self.image_ratio = RATIO.get(self.kind, "3:2")

    @api.depends("request", "draft")
    def _compute_name(self):
        for item in self:
            title = (item.draft or {}).get("title") or {}
            item.name = title.get("en") or " ".join((item.request or "").split())[:80]

    def _compute_can(self):
        provider = self.env["sameh.ai.provider"]
        self.can_write = bool(provider._providers("studio"))
        self.can_review = bool(provider._providers("review"))
        self.can_draw = provider._can_generate_images()

    def _record(self):
        """The page this item made or improves."""
        self.ensure_one()
        number = self.result_id or self.source_id
        return self.env[self.kind].browse(number).exists() if number and self.kind in self.env else None

    @api.model
    def _arabic(self, website):
        languages = website.language_ids or self.env["res.lang"].search([])
        return languages.filtered(lambda lang: lang.code.startswith("ar"))[:1].code

    # ------------------------------------------------------------------
    # Preview. Whatever the model wrote is escaped.
    # ------------------------------------------------------------------

    @api.model
    def _list_html(self, items):
        return Markup("<ul>%s</ul>") % Markup("").join(Markup("<li>%s</li>") % item for item in items) if items else Markup("")

    @api.model
    def _content(self, draft, lang):
        parts, in_list = [], False
        for block in draft.get("blocks") or []:
            is_item = block["tag"] == "li"
            if is_item != in_list:
                parts.append(Markup("<ul>") if is_item else Markup("</ul>"))
                in_list = is_item
            tag = Markup(block["tag"])
            parts.append(Markup("<%s>%s</%s>") % (tag, block[lang] or block["en"], tag))
        if in_list:
            parts.append(Markup("</ul>"))
        parts.append(self._list_html([
            Markup('<a href="%s">%s</a>') % (link["url"], link["title" if lang == "en" else "title_ar"]) for link in draft.get("links") or []]))
        return Markup("").join(parts)

    def _draft_html(self, lang):
        draft = self.draft

        def text(name):
            return (draft.get(name) or {}).get(lang) or ""

        html = Markup("<h1>%s</h1><p><strong>%s</strong></p>%s") % (text("title"), text("summary"), self._content(draft, lang))
        for name, title in (("problems", _("Common problems")), ("coverage", _("What Odoo covers"))):
            if draft.get(name):
                html += Markup("<h2>%s</h2>%s") % (title, self._list_html([pair[lang] for pair in draft[name]]))
        if draft.get("faq"):
            html += Markup("<h2>%s</h2>") % _("Questions")
            for faq in draft["faq"]:
                html += Markup("<h3>%s</h3><p>%s</p>") % (faq["question"][lang], faq["answer"][lang])
        if text("button"):
            html += Markup("<p><b>[ %s ]</b></p>") % text("button")
        if text("meta_title"):
            html += Markup("<hr/><p><small>%s: %s<br/>%s</small></p>") % (_("Search result"), text("meta_title"), text("meta_description"))
        return html

    @api.depends("draft", "original")
    def _compute_preview(self):
        for item in self:
            old = item.original
            for lang, code in (("en", "en_US"), ("ar", self._arabic(item.website_id))):
                item["preview_" + lang] = item.draft and self._wrap(item._draft_html(lang), lang)
                post = item.kind == "blog.post"
                item["old_" + lang] = old and self._wrap(Markup("<h1>%s</h1><p><strong>%s</strong></p>%s") % (
                    (not post and self._stored(old, "h1", code)) or self._stored(old, "name", code),
                    self._stored(old, "subtitle" if post else "summary", code),
                    # The saved text of this website, written by its editors: shown as it is.
                    Markup(self._stored(old, HTML_FIELD.get(item.kind), code)),
                ), lang)

    @api.model
    def _wrap(self, html, lang):
        return Markup('<div dir="%s" lang="%s">%s</div>') % ("rtl" if lang == "ar" else "ltr", lang, html)

    @api.model
    def _stored(self, original, field, code):
        value = original.get(field)
        return (value.get(code) or value.get("en_US") or "") if isinstance(value, dict) else ""

    def _compute_source(self):
        for item in self:
            record = item.source_id and item._record()
            item.source_published = bool(record and "is_published" in record._fields and record.is_published)
            old = self._stored(item.original or {}, HTML_FIELD.get(item.kind), "en_US")
            images, links = len(re.findall(r"<img\b", old)), len(re.findall(r"<a\b", old))
            item.lost_note = _(
                "The page text now has %(images)s pictures and %(links)s links inside. The new text replaces them.",
                images=images, links=links) if images or links else False

    # ------------------------------------------------------------------
    # Writing
    # ------------------------------------------------------------------

    def action_improve_ref(self):
        """Any page of the website, also of modules without an Improve button."""
        self.ensure_one()
        page = self.improve_ref
        if not page or self.state != "new":
            raise UserError(_("Choose the page to improve."))
        if page._name == "sameh.ad":
            raise UserError(_("Write a new offer instead: it needs your approval anyway."))
        self.unlink()
        return self._open_for(page)

    @api.model
    def _open_for(self, record):
        record.ensure_one()
        record.check_access("write")
        item = self.search([("kind", "=", record._name), ("source_id", "=", record.id), ("state", "in", ("new", "ready"))], limit=1)
        if not item:
            item = self.create({
                "kind": record._name, "source_id": record.id,
                "website_id": record.website_id.id or self.env["website"].get_current_website().id,
                "request": _("Make this page clearer and more useful for a possible client: %s", record.display_name),
                "image_ratio": RATIO.get(record._name, "3:2"), "original": self._snapshot(record),
            })
        return item._action_form()

    def _action_form(self):
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id, "views": [[False, "form"]]}

    @api.model
    def _snapshot(self, record):
        """All languages of the texts, exactly as stored."""
        names = [name for name in dict.fromkeys([*FIELDS[record._name], HTML_FIELD.get(record._name)])
                 if name in record._fields and name not in KEPT and record._fields[name].translate and record._fields[name].store]
        record.flush_recordset(names)
        row = self.env.execute_query(SQL(
            "SELECT %s FROM %s WHERE id = %s", SQL(", ").join(map(SQL.identifier, names)), SQL.identifier(record._table), record.id))[0]
        return dict(zip(names, row))

    def action_write(self):
        """First draft, or a new version after a change request."""
        self.ensure_one()
        self.check_access("write")
        if self.state not in ("new", "ready"):
            raise UserError(_("This item is finished. Create a new one."))
        website, page_like = self.website_id, self.kind != "sameh.ad"
        pages, listing = self.env["sameh.ai.suggestion"]._page_list(website)
        schema, task = dict(SCHEMAS[self.kind]), TASKS[self.kind] + COMMON
        data = {"owner_request": self.request, "pages": listing, "published_texts": self._published_texts()}
        if page_like:
            task += PAGE_TASK
        if self.source_id:
            old, html = self.original or {}, HTML_FIELD.get(self.kind)
            task += (" This is an improvement of an existing page, given in current_page. Keep its correct facts and its subject, keep what is already "
                     "good, and make it clearer and more complete.")
            data["current_page"] = {lang: {
                name: "\n".join(html_lines(self._stored(old, name, code))) if name == html else self._stored(old, name, code) for name in old
            } for lang, code in (("en", "en_US"), ("ar", self._arabic(website) or "en_US"))}
        elif page_like and self.kind != "sameh.case.study":
            schema.update(FAQ)
            task += " faq: 3 to 5 questions a client really asks, with short answers."
        if self.kind == "sameh.case.study":
            data["project_facts"] = self._project_facts()
        if self.service_id and not page_like:
            service = self.service_id.with_context(lang="en_US")
            data["offered_service"] = {
                "name": service.name, "summary": service.summary or "", "text": "\n".join(html_lines(service.body))[:6000]}
        if self.draft and (self.change_request or "").strip():
            data["draft_now"] = {key: value for key, value in self.draft.items() if key != "links"}
            data["change_request"] = self.change_request
            task += " draft_now is your earlier draft. Return the complete draft again with change_request applied, and change nothing else."
        result = self.env["sameh.ai.provider"]._generate_json(
            "studio", task, _object(schema), data, max_tokens=16000, think=False, timeout=180)
        draft = self._clean(result, schema, pages)
        self.write({
            "draft": draft, "state": "ready", "change_request": False, "claims_checked": False, "review_notes": False,
            "claims": self._claims_text(_lines(result["claims_to_confirm"]), draft),
            # A picture that is already there keeps its own description.
            **({} if self.attachment_id else {
                "image_prompt": result["image_prompt"].strip(), "image_alt_en": draft["image_alt"]["en"], "image_alt_ar": draft["image_alt"]["ar"]}),
        })

    def _project_facts(self):
        """What is known about the project, and the public title and description of the client's site."""
        project = self._record() if self.source_id else self.env["sameh.case.study"].new({"url": self.project_url, "website_id": self.website_id.id})
        if hasattr(type(project), "_sw_ai_facts"):  # sameh_work
            facts = project._sw_ai_facts()
            facts["text"] = "\n".join(html_lines(facts.get("text")))
        else:
            facts = {
                "name": project.name or "", "website": project.url or "", "country": project.country or "", "sector": project.client_sector or "",
                "odoo_version": project.odoo_version or "", "services": project.service_ids.mapped("name")}
        return {key: value for key, value in facts.items() if value}

    def _published_texts(self):
        chunks = self.env["sameh.ai.chunk"]._search_text(self.website_id, self.website_id.default_lang_id.code, self.request)
        return [{"title": chunk.title, "text": chunk.content} for chunk in chunks]

    @api.model
    def _claims_text(self, claims, draft):
        if YEARS.search(json.dumps(draft, ensure_ascii=False)):
            claims = [_("The text names a number of years. Your rule is to leave that out: ask for a change."), *claims]
        return "\n".join("- " + claim for claim in dict.fromkeys(claims)) or _("The AI listed none. Check every statement.")

    @api.model
    def _clean(self, result, schema, pages):
        draft = {name: _pair(result[name]) for name, kind in schema.items() if kind is PAIR}
        for name in ("problems", "coverage"):
            if name in schema:
                draft[name] = [pair for pair in map(_pair, result[name]) if pair["en"] and pair["ar"]]
        if "faq" in schema:
            faqs = [{"question": _pair(faq["question"]), "answer": _pair(faq["answer"])} for faq in result["faq"]]
            draft["faq"] = [faq for faq in faqs if all([*faq["question"].values(), *faq["answer"].values()])]
        if "blocks" in schema:
            draft["blocks"] = [{"tag": block["tag"], **_pair(block)} for block in result["blocks"] if _pair(block)["en"]]
            draft["links"] = [
                {"url": pages[number]["url"], "title": pages[number]["title"], "title_ar": pages[number].get("title_ar") or pages[number]["title"]}
                for number in dict.fromkeys(result["related_page_ids"]) if number in pages][:6]
        required = [draft["title"], *([draft["name"]] if "name" in schema else []), *([draft["button"]] if self.kind == "sameh.ad" else [])]
        if not all(value for pair in required for value in pair.values()) or ("blocks" in schema and not draft["blocks"]):
            raise SamehAiError(_("The AI service sent an incomplete text. Please try again."), "bad_answer")
        return draft

    def action_review(self):
        """Work together: a second provider reads the draft."""
        self.ensure_one()
        self.check_access("write")
        if self.state != "ready":
            raise UserError(_("There is no draft to check."))
        result = self.env["sameh.ai.provider"]._generate_json(
            "review", REVIEW_TASK, REVIEW_SCHEMA,
            {"owner_request": self.request, "draft": self.draft, "published_texts": self._published_texts()}, max_tokens=4000, think=True, timeout=120)
        claims = [line.removeprefix("- ") for line in (self.claims or "").split("\n") if line.startswith("- ")]
        self.write({
            "review_notes": "\n".join("- " + note for note in _lines(result["notes"])) or _("The second AI found nothing to change."),
            "claims": self._claims_text(claims + _lines(result["claims_to_confirm"]), self.draft),
        })

    def action_use_notes(self):
        self.ensure_one()
        if self.review_notes and self.review_notes.startswith("- "):
            self.change_request = self.review_notes
            self.action_write()

    # ------------------------------------------------------------------
    # Picture
    # ------------------------------------------------------------------

    def action_make_image(self):
        self.ensure_one()
        self.check_access("write")
        old = self.attachment_id
        self.write({
            "attachment_id": self.env["sameh.ai.provider"]._generate_image(self.image_prompt, self.image_ratio, self.name).id,
            "image_accepted": False})
        old.unlink()

    def action_use_image(self):
        self.ensure_one()
        if not self.attachment_id:
            return
        if not self.image_alt_en or not self.image_alt_ar:
            raise UserError(_("Write what the picture shows, in English and in Arabic."))
        self.image_accepted = True
        record = self._record()
        if record:
            self._apply_image(record)

    def _apply_image(self, record):
        record.check_access("write")
        alt = "image_alt"
        if record._name == "blog.post":
            alt = "cover_alt"
            # Visitors read a cover straight from its attachment.
            cover = self.attachment_id.sudo().copy({"res_model": "blog.post", "res_id": record.id, "public": True})
            properties = json.loads(record.cover_properties or "{}")
            properties["background-image"] = "url(/web/image/%d)" % cover.id
            properties.setdefault("resize_class", "o_half_screen_height")
            record.cover_properties = json.dumps(properties)
        else:
            record.image_1920 = self.attachment_id.datas
        self._write_languages(record, {alt: {"en": self.image_alt_en, "ar": self.image_alt_ar}})

    # ------------------------------------------------------------------
    # Accept
    # ------------------------------------------------------------------

    def _write_languages(self, record, values):
        record.with_context(lang="en_US").write({field: pair["en"] for field, pair in values.items()})
        arabic = self._arabic(self.website_id)
        if arabic:
            record.with_context(lang=arabic).write({field: pair["ar"] for field, pair in values.items() if pair["ar"]})

    def _write_html(self, record, field, content):
        """``content``: function(language) -> html. Both languages have the same structure."""
        record.with_context(lang="en_US")[field] = content("en")
        arabic = self._arabic(self.website_id)
        if arabic:
            terms = record._fields[field].get_trans_terms
            record.update_field_translations(field, {arabic: dict(zip(terms(content("en")), terms(content("ar"))))})

    def _values(self, record):
        names = FIELDS[self.kind]
        if self.source_id:
            names = {field: key for field, key in names.items()
                     if field not in KEPT and (field != "name" or self.kind == "blog.post")}
        return {field: self.draft[key] for field, key in names.items()
                if field in record._fields and self.draft.get(key) and self.draft[key]["en"]}

    def _new_values(self, Model):
        values = {field: pair["en"] for field, pair in self._values(Model).items()}
        if "website_id" in Model._fields and self.env["website"].search_count([]) > 1:
            values["website_id"] = self.website_id.id
        if self.kind == "blog.post":
            blog = self.blog_id or self.env["blog.blog"].search(self.website_id.website_domain(), limit=1)
            if not blog:
                raise UserError(_("Create a blog first."))
            values["blog_id"] = blog.id
        elif self.kind == "sameh.case.study" and self.project_url:
            values["url"] = self.project_url if "://" in self.project_url else "https://" + self.project_url.strip()
        elif self.kind == "sameh.ad":
            values.update(name=self.draft["title"]["en"], service_id=self.service_id.id,
                          link_type="service" if self.service_id else "whatsapp", made_with_ai=True)
        if "sa_needs_review" in Model._fields:
            values.update(sa_needs_review=True, sa_claims=self.claims)
        return values

    def action_accept(self):
        self.ensure_one()
        self.check_access("write")
        if self.state != "ready" or not self.draft:
            raise UserError(_("There is no draft to accept."))
        Model = self.env[self.kind].with_context(lang="en_US")
        if self.source_id:
            record = Model.browse(self.source_id).exists()
            if not record:
                raise UserError(_("The page does not exist any more."))
            if self.source_published and not self.claims_checked:
                raise UserError(_("Visitors see this page now. Tick that you checked the new text before it replaces the old one."))
            self.original = self._snapshot(record)
            if not self.source_published and "sa_needs_review" in record._fields:
                record.write({"sa_needs_review": True, "sa_claims": self.claims})
        else:
            record = Model.create(self._new_values(Model))
            self.result_id = record.id
            self._create_faq(record)
        self._write_languages(record, self._values(record))
        html = HTML_FIELD.get(self.kind)
        if html:
            self._write_html(record, html, lambda lang: self._content(self.draft, lang) + (
                self._faq_html(lang) if self.kind == "blog.post" else Markup("")))
        for name in ("problems", "coverage"):
            if self.draft.get(name) and name in record._fields:
                self._write_html(record, name, lambda lang, name=name: self._list_html([pair[lang] for pair in self.draft[name]]))
        if self.image_accepted and self.attachment_id and not self.source_id:
            self._apply_image(record)
        # An offer has its own approval. An industry page and a project are held back by this item, see _register_hook.
        self.write({"state": "accepted", "needs_review": self.kind in HELD and not self.source_published})
        return self.action_open()

    def _faq_html(self, lang):
        if not self.draft.get("faq"):
            return Markup("")
        title = {"en": "Common questions", "ar": "أسئلة شائعة"}[lang]
        return Markup("<h2>%s</h2>%s") % (title, Markup("").join(
            Markup("<h3>%s</h3><p>%s</p>") % (faq["question"][lang], faq["answer"][lang]) for faq in self.draft["faq"]))

    def _create_faq(self, record):
        if "faq_ids" not in record._fields:
            return
        owner = record._fields["faq_ids"].inverse_name
        for sequence, faq in enumerate(self.draft.get("faq") or [], 1):
            question = self.env["sameh.service.faq"].with_context(lang="en_US").create({
                owner: record.id, "sequence": sequence * 10, "name": faq["question"]["en"], "answer": Markup("<p>%s</p>") % faq["answer"]["en"]})
            self._write_languages(question, {"name": faq["question"]})
            self._write_html(question, "answer", lambda lang, faq=faq: Markup("<p>%s</p>") % faq["answer"][lang])

    def action_restore(self):
        """Put the texts from before the improvement back, in every language."""
        self.ensure_one()
        record = self.source_id and self.state == "accepted" and self._record()
        if not record:
            raise UserError(_("There is no earlier text to put back."))
        record.check_access("write")
        # Only the columns of a snapshot, whatever the stored value holds.
        names = [name for name in self._snapshot(record) if name in self.original]
        self.env.cr.execute(SQL(
            "UPDATE %s SET %s WHERE id = %s", SQL.identifier(record._table), SQL(", ").join(
                SQL("%s = %s::jsonb", SQL.identifier(name), json.dumps(self.original[name]) if self.original[name] else None)
                for name in names), record.id))
        record.invalidate_recordset()
        # The ordinary write renews the date and the texts the assistant reads.
        record.write({"sa_needs_review": False, "sa_claims": False} if "sa_needs_review" in record._fields else {})
        self.write({"state": "ready", "claims_checked": False, "needs_review": False})

    def action_reviewed(self):
        self.ensure_one()
        self.check_access("write")
        self.needs_review = False

    def action_discard(self):
        self.filtered(lambda item: item.state in ("new", "ready")).state = "discarded"

    def action_reopen(self):
        for item in self.filtered(lambda item: item.state == "discarded"):
            item.state = "ready" if item.draft else "new"

    def action_open(self):
        record = self._record()
        if not record:
            raise UserError(_("The page does not exist any more."))
        return {"type": "ir.actions.act_window", "res_model": record._name, "res_id": record.id, "views": [[False, "form"]]}

    # ------------------------------------------------------------------
    # sameh.industry and sameh.credential belong to modules that may be missing, so they cannot be inherited here.
    # ------------------------------------------------------------------

    def _register_hook(self):
        super()._register_hook()
        for name in (*HELD, "sameh.credential"):
            Model = self.env.registry.get(name)
            if Model is not None and "sa_origin_write" not in Model.__dict__:
                Model.sa_origin_write = Model.write
                Model.write = self._watched_write(Model.write)

    @api.model
    def _watched_write(self, origin):
        def write(records, vals):
            result = origin(records, vals)
            records.env["sameh.ai.chunk"]._forget(records._name, records.ids)
            if (vals.get("is_published") or vals.get("website_published")) and records.env["sameh.ai.studio"].sudo().search_count([
                ("kind", "=", records._name), ("needs_review", "=", True),
                "|", ("result_id", "in", records.ids), ("source_id", "in", records.ids)], limit=1):
                raise ValidationError(records.env._(
                    'This page is an AI draft. Check it, then open it in AI Studio and press "Mark as Reviewed" before you publish it.'))
            return result
        return write
