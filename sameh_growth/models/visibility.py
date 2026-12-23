import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..tools import host_in, host_of


class SamehVisibilityPlatform(models.Model):
    _name = "sameh.visibility.platform"
    _description = "AI Search Platform"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    provider = fields.Selection([
        ("manual", "By hand or by file"),
        ("openai", "OpenAI API with web search"),
        ("perplexity", "Perplexity API"),
    ], "How It Is Checked", default="manual", required=True)
    api_model = fields.Char("Model", help="Model name of the API, for OpenAI only. Take it from their documentation.")
    is_ready = fields.Boolean("Automatic Check Ready", compute="_compute_is_ready")

    _name_uniq = models.Constraint("UNIQUE(name)", "This platform already exists.")

    @api.depends("provider", "api_model")
    def _compute_is_ready(self):
        Provider = self.env["sameh.visibility.provider"]
        for platform in self:
            platform.is_ready = Provider._is_ready(platform)


class SamehVisibilityCompetitor(models.Model):
    _name = "sameh.visibility.competitor"
    _description = "Competitor"
    _order = "name"

    name = fields.Char(required=True)
    website = fields.Char(help="Used to find the competitor in the sources of an answer.")
    check_ids = fields.Many2many(
        "sameh.visibility.check", "sameh_visibility_check_competitor_rel", "competitor_id", "check_id", "Results")
    check_count = fields.Integer("Times Named", compute="_compute_check_count")

    _name_uniq = models.Constraint("UNIQUE(name)", "This competitor already exists.")

    @api.depends("check_ids")
    def _compute_check_count(self):
        for competitor in self:
            competitor.check_count = len(competitor.check_ids)


class SamehVisibilityQuestion(models.Model):
    _name = "sameh.visibility.question"
    _description = "Tracked Question"
    _order = "sequence, id"

    name = fields.Char("Question", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    language = fields.Selection([("en", "English"), ("ar", "Arabic")], required=True, default="en")
    market = fields.Selection([
        ("any", "Any"), ("eg", "Egypt"), ("sa", "Saudi Arabia"), ("ae", "UAE"), ("qa", "Qatar"),
    ], required=True, default="any")
    service_id = fields.Many2one("sameh.service", "Related Service", ondelete="set null")
    # The prepared questions are installed before the service pages exist.
    service_key = fields.Char(help="Address of a service. Filled into Related Service once that page exists.")
    check_ids = fields.One2many("sameh.visibility.check", "question_id", "Results")
    last_check_date = fields.Date("Last Checked", compute="_compute_state", store=True)
    state = fields.Selection([
        ("never", "Not checked yet"), ("absent", "We are absent"),
        ("mentioned", "Mentioned"), ("cited", "Website cited"),
    ], "Latest Result", compute="_compute_state", store=True, default="never")

    _name_uniq = models.Constraint("UNIQUE(name)", "This question is already tracked.")

    @api.model
    def _link_services(self):
        for question in self.search([("service_id", "=", False), ("service_key", "!=", False)]):
            service = self.env["sameh.service"].search([("slug", "=", question.service_key)], limit=1)
            if service:
                question.write({"service_id": service.id, "service_key": False})

    def _latest_checks(self):
        """The newest result of each platform."""
        self.ensure_one()
        latest = {}
        for check in self.check_ids.sorted(lambda c: (c.date, c._origin.id or 0)):
            latest[check.platform_id.id] = check
        return self.env["sameh.visibility.check"].union(*latest.values())

    @api.depends("check_ids.date", "check_ids.platform_id", "check_ids.brand_mentioned", "check_ids.site_cited")
    def _compute_state(self):
        for question in self:
            latest = question._latest_checks()
            question.last_check_date = max(latest.mapped("date"), default=False)
            question.state = (
                "never" if not latest else "cited" if any(latest.mapped("site_cited"))
                else "mentioned" if any(latest.mapped("brand_mentioned")) else "absent")

    def action_check_now(self):
        self.check_access("write")
        platforms = self.env["sameh.visibility.platform"].search([]).filtered("is_ready")
        if not platforms:
            message = _("No API is configured. Ask the question in the app yourself and add the result by hand.")
        else:
            done, errors = self.env["sameh.visibility.check"]._run_automatic(platforms, self)
            message = _("%s results saved. Review them before you use them.", done)
            if errors:
                message += " " + " ".join(errors)
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {"title": _("AI Visibility"), "message": message, "sticky": bool(platforms),
                       "next": {"type": "ir.actions.client", "tag": "soft_reload"}},
        }


class SamehVisibilityCheck(models.Model):
    _name = "sameh.visibility.check"
    _description = "AI Visibility Result"
    _order = "date desc, id desc"
    _rec_name = "question_id"

    question_id = fields.Many2one("sameh.visibility.question", required=True, index=True, ondelete="cascade")
    platform_id = fields.Many2one("sameh.visibility.platform", required=True, index=True, ondelete="restrict")
    date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    method = fields.Selection([
        ("manual", "By hand"), ("csv", "File"), ("api", "API"),
    ], required=True, default="manual", readonly=True)
    language = fields.Selection(related="question_id.language", store=True)
    market = fields.Selection(related="question_id.market", store=True)
    service_id = fields.Many2one(related="question_id.service_id", store=True)
    brand_mentioned = fields.Boolean("We Are Mentioned")
    site_cited = fields.Boolean("Our Website Is Cited")
    cited_url = fields.Char("Cited Address")
    competitor_ids = fields.Many2many(
        "sameh.visibility.competitor", "sameh_visibility_check_competitor_rel", "check_id", "competitor_id",
        "Competitors Named")
    accuracy = fields.Selection([
        ("none", "Not described"), ("review", "To review"), ("yes", "Correct"),
        ("partly", "Partly wrong"), ("no", "Wrong"),
    ], "Description of Us", default="none", required=True)
    notes = fields.Text()
    evidence = fields.Text("Answer Text", help="The answer, or the part about us, as it was shown.")
    # For averages in the graph and pivot views
    mention_rate = fields.Float("Mentioned (%)", compute="_compute_rates", store=True, aggregator="avg")
    cited_rate = fields.Float("Cited (%)", compute="_compute_rates", store=True, aggregator="avg")

    @api.depends("brand_mentioned", "site_cited")
    def _compute_rates(self):
        for check in self:
            check.mention_rate = 100.0 if check.brand_mentioned else 0.0
            check.cited_rate = 100.0 if check.site_cited else 0.0

    @api.constrains("cited_url")
    def _check_cited_url(self):
        for check in self:
            if check.cited_url and not (check.cited_url.startswith(("https://", "http://")) and host_of(check.cited_url)):
                raise ValidationError(_("The cited address must be a full http or https address."))

    @api.constrains("date")
    def _check_date(self):
        for check in self:
            if check.date > fields.Date.context_today(self):
                raise ValidationError(_("A result cannot have a date in the future."))

    @api.model
    def _analyse(self, text, urls):
        """Values found in an answer. Whether the description of us is correct
        is always left to a person."""
        website = self.env["website"].get_current_website()

        def named(term):
            return bool(re.search(r"(?<!\w)%s(?!\w)" % re.escape(term), text or "", re.I))

        own_host = host_of(website.domain).removeprefix("www.")
        cited = [url for url in urls if own_host and host_in(host_of(url), (own_host,))]
        mentioned = any(named(term) for term in website._get_brand_terms())
        hosts = {host_of(url) for url in urls}
        competitors = self.env["sameh.visibility.competitor"].search([]).filtered(
            lambda c: named(c.name) or (c.website and any(
                host_in(host, (host_of(c.website if "//" in c.website else "//" + c.website).removeprefix("www.") or "-",))
                for host in hosts)))
        return {
            "brand_mentioned": mentioned, "site_cited": bool(cited), "cited_url": cited[0] if cited else False,
            "competitor_ids": [(6, 0, competitors.ids)], "accuracy": "review" if mentioned else "none",
        }

    @api.model
    def _run_automatic(self, platforms, questions):
        Provider = self.env["sameh.visibility.provider"]
        done, errors = 0, []
        for platform in platforms:
            for question in questions:
                try:
                    text, urls = Provider._ask(platform, question)
                except Provider.ProviderError as error:
                    errors.append("%s: %s" % (platform.name, error))
                    break
                evidence = text + ("\n\n" + "\n".join(urls) if urls else "")
                self.create({
                    "question_id": question.id, "platform_id": platform.id, "method": "api",
                    "evidence": evidence, **self._analyse(text, urls),
                })
                done += 1
        return done, errors

    @api.model
    def _cron_automatic_checks(self):
        platforms = self.env["sameh.visibility.platform"].search([]).filtered("is_ready")
        if platforms:
            self._run_automatic(platforms, self.env["sameh.visibility.question"].search([]))
