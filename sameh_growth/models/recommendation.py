from datetime import timedelta

from odoo import _, api, fields, models
from odoo.fields import Domain

from ..tools import clean_path, has_arabic, same_topic

LOW_CTR = 2.0
MIN_PAGE_IMPRESSIONS = 100
MAX_POSITION = 20
MIN_QUERY_IMPRESSIONS = 20
LEAD_DAYS = 90


class SamehGrowthRecommendation(models.Model):
    """What to do next. Every line comes from a fixed rule over stored data."""
    _name = "sameh.growth.recommendation"
    _description = "Growth To-do"
    _order = "score desc, id"

    key = fields.Char(required=True, readonly=True, index=True)
    category = fields.Selection([
        ("ctr", "Few clicks in search"),
        ("query", "Search phrase without a page"),
        ("service_leads", "Service without requests"),
        ("service_posts", "Service without articles"),
        ("meta", "Missing search texts"),
        ("arabic", "Missing Arabic"),
        ("review", "Article to review"),
        ("absent", "Absent from AI answers"),
        ("accuracy", "Wrong description of us"),
        ("unchecked", "Questions not checked"),
    ], required=True, readonly=True)
    name = fields.Char("What to Do", required=True, readonly=True)
    reason = fields.Char("Why", readonly=True)
    evidence = fields.Char(readonly=True)
    score = fields.Integer("Priority", readonly=True, help="0 to 100. The rules are described in the README.")
    res_model = fields.Char(readonly=True)
    res_id = fields.Integer(readonly=True)
    state = fields.Selection([
        ("open", "To do"), ("done", "Done"), ("dismissed", "Not needed"),
    ], default="open", required=True)
    last_seen = fields.Datetime(readonly=True)

    _key_uniq = models.Constraint("UNIQUE(key)", "This recommendation already exists.")

    def action_open_record(self):
        self.ensure_one()
        if self.res_model not in self.env or not self.env[self.res_model].browse(self.res_id).exists():
            return False
        return {
            "type": "ir.actions.act_window", "res_model": self.res_model, "res_id": self.res_id,
            "views": [(False, "form")], "target": "current",
        }

    def action_done(self):
        self.state = "done"

    def action_dismiss(self):
        self.state = "dismissed"

    def action_reopen(self):
        self.state = "open"

    # ------------------------------------------------------------------
    # Rules
    # ------------------------------------------------------------------

    @api.model
    def _refresh(self):
        """Run all rules. "Not needed" is remembered. "Done" returns when the
        same fact is still true a week later."""
        now = fields.Datetime.now()
        self.env["sameh.visibility.question"].sudo()._link_services()
        Recommendation = self.sudo().with_context(active_test=False)
        existing = {record.key: record for record in Recommendation.search([])}
        found = {}
        for method in (
            self._rule_ctr, self._rule_query, self._rule_services, self._rule_texts, self._rule_review,
            self._rule_visibility,
        ):
            for vals in method():
                record = vals.pop("record", None)
                if record:
                    vals.update(res_model=record._name, res_id=record.id)
                found[vals["key"]] = dict(vals, score=max(0, min(100, round(vals["score"]))), last_seen=now)
        to_create = []
        for key, vals in found.items():
            record = existing.get(key)
            if not record:
                to_create.append(vals)
                continue
            if record.state == "done" and record.write_date < now - timedelta(days=7):
                vals["state"] = "open"
            if record.state != "done" or "state" in vals:
                record.write(vals)
        Recommendation.create(to_create)
        # The fact is gone: the work was done.
        Recommendation.union(*(r for key, r in existing.items() if key not in found and r.state != "dismissed")).unlink()
        return len(found)

    @api.model
    def _published(self, model):
        domain = Domain("is_published", "=", True)
        if model == "blog.post":
            domain &= Domain("post_date", "<=", fields.Datetime.now())
        return self.env[model].sudo().search(domain)

    @api.model
    def _content_models(self):
        return [model for model, _title in self.env["website"]._sg_content_models()] + ["sameh.page"]

    @api.model
    def _records_by_path(self):
        codes = self.env["website"]._sg_lang_codes()
        return {clean_path(record.website_url, codes): record
                for model in self._content_models() for record in self._published(model)}

    @api.model
    def _page_key(self, record):
        return "%s:%s" % (record._name, record.id)

    @api.model
    def _rule_ctr(self):
        codes = self.env["website"]._sg_lang_codes()
        records = self._records_by_path()
        for line in self.env["sameh.search.metric"].sudo()._latest("page"):
            if line.impressions < MIN_PAGE_IMPRESSIONS or line.ctr >= LOW_CTR or line.position > MAX_POSITION:
                continue
            record = records.get(clean_path(line.value, codes)) or line
            yield {
                "key": "ctr:%s" % line.value, "category": "ctr", "record": record,
                "name": _("Rewrite the search title and description of %s", line.value),
                "reason": _("The page is shown on the first two result pages, but few people open it."),
                "evidence": _("%(impressions)s impressions, %(ctr).1f%% clicks, position %(position).1f (%(start)s to %(end)s)",
                              impressions=line.impressions, ctr=line.ctr, position=line.position,
                              start=line.date_from, end=line.date_to),
                "score": 60 + min(35, line.impressions / 100),
            }

    @api.model
    def _topics(self):
        """Every phrase our published pages answer, in both languages."""
        phrases = set()
        for model in self._content_models():
            records = self._published(model)
            for lang in self.env["res.lang"].sudo().search([]):
                for record in records.with_context(lang=lang.code):
                    phrases.add(record.name)
                    if "focus_keyword" in record._fields:
                        phrases.add(record.focus_keyword)
                        phrases.update((record.secondary_keywords or "").split(","))
        return {phrase.strip() for phrase in phrases if phrase and phrase.strip()}

    @api.model
    def _rule_query(self):
        lines = self.env["sameh.search.metric"].sudo()._latest("query").filtered(
            lambda line: line.impressions >= MIN_QUERY_IMPRESSIONS)
        if not lines:
            return
        topics = self._topics()
        website = self.env["website"].get_current_website()
        brand = website._get_brand_terms()
        for line in lines:
            if any(same_topic(line.value, phrase) for phrase in [*topics, *brand]):
                continue
            yield {
                "key": "query:%s" % line.value, "category": "query", "record": line,
                "name": _("Decide which page should answer \"%s\"", line.value),
                "reason": _("People find us with this phrase, but no published page targets it. Add it to a page that fits, or write one if you offer this."),
                "evidence": _("%(impressions)s impressions, %(clicks)s clicks, position %(position).1f",
                              impressions=line.impressions, clicks=line.clicks, position=line.position),
                "score": 45 + min(35, line.impressions / 20),
            }

    @api.model
    def _rule_services(self):
        since = fields.Datetime.subtract(fields.Datetime.now(), days=LEAD_DAYS)
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        views = self.env["sameh.growth.dashboard"]._page_views(since)
        for service in self._published("sameh.service"):
            seen = views.get(service.website_url, 0)
            # A page nobody visits, or a new one, says nothing about its text.
            if seen >= 20 and not Lead.search_count(
                    [("ss_service_id", "=", service.id), ("create_date", ">=", since)], limit=1):
                yield {
                    "key": "service_leads:%s" % service.id, "category": "service_leads", "record": service,
                    "name": _("Improve the offer and the call to action of %s", service.name),
                    "reason": _("People read this page and nobody asked about the service."),
                    "evidence": _("%(views)s page views and no request in %(days)s days", views=seen, days=LEAD_DAYS),
                    "score": 65 + min(25, seen / 20),
                }
            if not service._ss_posts(limit=1):
                yield {
                    "key": "service_posts:%s" % service.id, "category": "service_posts", "record": service,
                    "name": _("Write an article that supports %s", service.name),
                    "reason": _("An article answers the questions people ask before they buy, and links to the service."),
                    "evidence": _("No published article is related to this service"), "score": 40,
                }

    @api.model
    def _rule_texts(self):
        arabic = self.env["res.lang"].sudo().search([("code", "=like", "ar%")], limit=1)
        for model in self._content_models():
            for record in self._published(model):
                key = self._page_key(record)
                missing = [label for field, label in (
                    ("website_meta_title", _("title")), ("website_meta_description", _("description")),
                ) if not record[field]]
                if missing:
                    yield {
                        "key": "meta:%s" % key, "category": "meta", "record": record,
                        "name": _("Write the search texts of %s", record.name),
                        "reason": _("Without them the search engine picks a text from the page."),
                        "evidence": _("Missing: %s", ", ".join(missing)),
                        "score": 55 if model == "sameh.service" else 45,
                    }
                if not arabic:
                    continue
                translated = record.with_context(lang=arabic.code)
                body = "content" if model == "blog.post" else "body"
                # The name of a project is a brand and may stay in Latin letters.
                missing = [record._fields[field]._description_string(self.env) for field in (
                    *(["name"] if model != "sameh.case.study" else []), body, "website_meta_title", "website_meta_description",
                ) if record[field] and not has_arabic(translated[field])]
                if missing:
                    yield {
                        "key": "arabic:%s" % key, "category": "arabic", "record": record,
                        "name": _("Add the Arabic text of %s", record.name),
                        "reason": _("Arabic visitors see English text on this page."),
                        "evidence": _("Not translated: %s", ", ".join(missing)),
                        "score": 58 if model == "sameh.service" else 48,
                    }

    @api.model
    def _review_days(self):
        try:
            return int(self.env["ir.config_parameter"].sudo().get_param("sameh_growth.review_days") or 180)
        except ValueError:
            return 180

    @api.model
    def _rule_review(self):
        days = self._review_days()
        limit = fields.Date.today() - timedelta(days=days)
        for post in self._published("blog.post"):
            last = post.last_reviewed_date or post.post_date.date()
            if last < limit:
                age = (fields.Date.today() - last).days
                yield {
                    "key": "review:%s" % post.id, "category": "review", "record": post,
                    "name": _("Review %s", post.name),
                    "reason": _("Odoo changes every year. Old steps cost trust with readers and answer engines."),
                    "evidence": _("Last reviewed on %(date)s, %(age)s days ago", date=last, age=age),
                    "score": 35 + min(30, (age - days) / 12),
                }

    @api.model
    def _rule_visibility(self):
        questions = self.env["sameh.visibility.question"].sudo().search([])
        for question in questions:
            latest = question._latest_checks()
            wrong = latest.filtered(lambda check: check.accuracy in ("partly", "no"))
            if wrong:
                yield {
                    "key": "accuracy:%s" % question.id, "category": "accuracy", "record": wrong[0],
                    "name": _("Correct what is said about us: %s", question.name),
                    "reason": _("A wrong description reaches people before they reach the website. State the facts clearly on the page about it."),
                    "evidence": ", ".join("%s (%s)" % (check.platform_id.name, check.date) for check in wrong),
                    "score": 85,
                }
            if question.state == "absent":
                competitors = latest.competitor_ids.mapped("name")
                yield {
                    "key": "absent:%s" % question.id, "category": "absent", "record": question.service_id or question,
                    "name": _("Answer this question clearly on the website: %s", question.name),
                    "reason": _("The checked answers do not mention us. A clear page can help, but nobody can promise a mention."),
                    "evidence": ", ".join("%s (%s)" % (check.platform_id.name, check.date) for check in latest) + (
                        ". " + _("Named instead: %s", ", ".join(competitors)) if competitors else ""),
                    "score": 50 + min(20, 5 * len(competitors)),
                }
        never = questions.filtered(lambda question: question.state == "never")
        if never:
            yield {
                "key": "unchecked", "category": "unchecked", "record": never[0],
                "name": _("Check the tracked questions"),
                "reason": _("Without results nothing is known about our visibility in AI answers."),
                "evidence": _("%(count)s of %(total)s questions were never checked", count=len(never), total=len(questions)),
                "score": 30,
            }
