import logging
import re
from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.addons.sameh_growth.models.ir_http import SESSION_KEY
from odoo.addons.sameh_growth.tools import SOURCE_CLASSES, clean_path, host_of
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools import SQL

from .website_track import DEVICES

_logger = logging.getLogger(__name__)
COOKIE = "sv_v"
TOKEN = re.compile(r"[0-9a-f]{32}")
HOT, WARM = 50, 25
HOT_MINUTES = 30
STAGES = [
    ("new", "New"), ("interested", "Interested"), ("contacted", "Contacted"), ("quoted", "Quoted"), ("won", "Won"), ("lost", "Lost"),
]
CONTACT_STATES = [
    ("none", "No usable number"), ("no_consent", "Number, WhatsApp not agreed"), ("ok", "May be contacted on WhatsApp"), ("stopped", "Asked for no contact"),
]
ACTION_POINTS = {
    "whatsapp": 30, "phone": 20, "email": 20, "form_start": 15, "form_sent": 40, "chat": 15, "chat_sent": 40, "ticket": 30, "offer": 10, "number": 40,
}
PER_DAY = 300  # lines of one visitor
NOTIFY_HOURS = 12  # one visitor
NOTIFY_PER_HOUR = 10  # all visitors


class WebsiteVisitor(models.Model):
    _inherit = "website.visitor"

    sv_own = fields.Boolean("My Own Visits", help="Left out of all numbers.")
    sv_landing = fields.Char("First Page", readonly=True)
    sv_source_class = fields.Selection(SOURCE_CLASSES, "Source", readonly=True, help="Where the first visit came from.")
    sv_source_host = fields.Char("Referring Website", readonly=True)
    sv_campaign = fields.Char("Campaign", readonly=True)
    sv_city = fields.Char("City", readonly=True)
    sv_device = fields.Selection(DEVICES, "Device", readonly=True)
    sv_last_track_id = fields.Many2one("website.track", "Last Page Line", readonly=True, ondelete="set null", index="btree_not_null")
    sv_last_page = fields.Char("Last Page", related="sv_last_track_id.sv_title")
    sv_service_id = fields.Many2one("sameh.service", "Last Service", readonly=True, ondelete="set null", index="btree_not_null")
    sv_industry = fields.Char("Last Industry", compute="_compute_sv_topics")
    sv_project = fields.Char("Last Project", compute="_compute_sv_topics")
    sv_article = fields.Char("Last Article", compute="_compute_sv_topics")
    sv_seconds = fields.Integer("Seconds on the Website", readonly=True)
    sv_time = fields.Char("Time on the Website", compute="_compute_sv_time")
    sv_views = fields.Integer("Pages Read", readonly=True)
    sv_score = fields.Integer("Interest", readonly=True, aggregator="avg", help="0 to 100, from the pages and actions of this visitor.")
    sv_level = fields.Selection([("hot", "Hot"), ("warm", "Warm"), ("cold", "Cold")], "Interest Level", readonly=True, default="cold")
    sv_reason = fields.Char("Why", compute="_compute_sv_reason")
    sv_points = fields.Html("Points", compute="_compute_sv_reason")
    sv_known = fields.Boolean("Known Person", compute="_compute_sv_known", store=True, compute_sudo=True)
    sv_person = fields.Char("Person", compute="_compute_sv_contact", compute_sudo=True)
    sv_contact_state = fields.Selection(CONTACT_STATES, "WhatsApp", compute="_compute_sv_contact", compute_sudo=True)
    sv_stage = fields.Selection(
        STAGES, "Follow-up", compute="_compute_sv_stage", inverse="_inverse_sv_stage", store=True, compute_sudo=True, group_expand=True)
    sv_chat = fields.Text("Conversation with the Assistant", compute="_compute_sv_chat")
    sv_notified = fields.Datetime("Owner Told on", readonly=True)

    # ------------------------------------------------------------------
    # Who is this browser
    # ------------------------------------------------------------------

    def _get_access_token(self):
        """Odoo's token changes with the connection and ends with the session. A
        visitor who agreed to optional cookies keeps the same one in a cookie."""
        token = super()._get_access_token()
        if request.env.user._is_public():
            kept = request.cookies.get(COOKIE) or ""
            if TOKEN.fullmatch(kept) and request.website._sv_remember():
                return kept
        return token

    def _handle_webpage_dispatch(self, website_page):
        """Odoo records on the server, also for people who did not agree to
        optional cookies, and skips cached and read-only pages. Here the browser
        reports every page once instead (see controllers/main.py)."""
        if request.website.sv_on:
            return None
        return super()._handle_webpage_dispatch(website_page)

    def _merge_visitor(self, target):
        """At sign-in: the older of the two visits says where the person came from."""
        if not target.sv_landing or (self.sv_landing and self.create_date < target.create_date):
            target.write({name: self[name] for name in ("sv_landing", "sv_source_class", "sv_source_host", "sv_campaign")})
        for name in ("sv_service_id", "sv_last_track_id"):
            if self[name] and (not target[name] or self.last_connection_datetime > target.last_connection_datetime):
                target[name] = self[name]
        result = super()._merge_visitor(target)
        target._sv_rescore()
        return result

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    @api.model
    def _sv_place(self):
        """(country id, city) from the GeoIP database of the server, when there is one. The address itself is not kept."""
        code = request.geoip.country_code
        country = self.env["res.country"].sudo().search([("code", "=", code)], limit=1) if code else self.env["res.country"]
        try:
            city = request.geoip.city.name
        except AttributeError:
            city = None
        return country.id, city or False

    @api.model
    def _sv_browser_device(self):
        agent = request.httprequest.user_agent.string or ""
        if re.search(r"iPad|Tablet|Android(?!.*Mobi)", agent):
            return "tablet"
        return "phone" if "Mobi" in agent else "computer"

    @api.model
    def _sv_open(self, page, key):
        """A page was opened by a visitor who may be remembered."""
        visitor = self._get_visitor_from_request(force_create=True)
        values = {}
        if visitor.lang_id.id != request.lang.id:
            values["lang_id"] = request.lang.id
        if not visitor.sv_landing:
            first = request.session.get(SESSION_KEY) or {}
            _country, city = self._sv_place()
            values.update({
                "sv_landing": first.get("page") or page["path"],
                "sv_source_class": first.get("class") or "unknown",
                "sv_source_host": first.get("host"),
                "sv_campaign": first.get("utm_campaign"),
                "sv_city": city,
                "sv_device": self._sv_browser_device(),
            })
        now = fields.Datetime.now()
        Track = self.env["website.track"].sudo()
        last = visitor.sv_last_track_id
        if last and last.sv_path == page["path"] and last.visit_datetime > now - timedelta(minutes=30):
            last.sv_key = key  # reloaded: the same reading goes on
        elif Track.search_count([("visitor_id", "=", visitor.id), ("visit_datetime", ">", now - timedelta(days=1))], limit=PER_DAY) < PER_DAY:
            is_return = bool(last) and visitor.visit_count != last.sv_visit
            if last and last.sv_visit == visitor.visit_count:
                last.sv_is_last = False
            track = Track.create({
                "visitor_id": visitor.id,
                "url": (request.httprequest.url_root.rstrip("/") + page["path"]),
                "page_id": page["page_id"], "visit_datetime": now,
                "sv_key": key, "sv_path": page["path"], "sv_kind": page["kind"], "sv_model": page["model"], "sv_res_id": page["id"],
                "sv_service_id": page["service_id"], "sv_visit": visitor.visit_count, "sv_is_last": True,
            })
            values["sv_last_track_id"] = track.id
            if page["service_id"]:
                values["sv_service_id"] = page["service_id"]
            if values:
                visitor.write(values)
                values = {}
            visitor._sv_rescore(returned_to=page["service_id"] if is_return else False)
        if values:
            visitor.write(values)
        return visitor

    def _sv_leave(self, key, seconds, depth):
        """The reader left the page or put it in the background. The same page can report more than once."""
        self.ensure_one()
        track = self.env["website.track"].sudo().search([("sv_key", "=", key), ("visitor_id", "=", self.id)], limit=1)
        if not track:
            return
        seconds, depth = min(max(seconds, 0), 1800), min(max(depth, 0), 100)
        track.write({"sv_seconds": max(track.sv_seconds, seconds), "sv_depth": max(track.sv_depth, depth)})
        self._sv_rescore()

    def _sv_act(self, action, page=None, model=False, res_id=False, service=None):
        """Note an action. The same action on the same page counts once in ten minutes."""
        self.ensure_one()
        website = self.website_id or self.env["website"].get_current_website()
        if page and "//" in page and host_of(page) != host_of(request.httprequest.url_root):
            page = None
        page = website._sv_page(page) if page else None
        Track = self.env["website.track"].sudo()
        now = fields.Datetime.now()
        path = page["path"] if page else False
        if Track.search_count([
                ("visitor_id", "=", self.id), ("sv_action", "=", action), ("sv_path", "=", path),
                *([("sv_res_id", "=", res_id)] if res_id else []),
                ("visit_datetime", ">", now - timedelta(minutes=10))], limit=1):
            return
        service_id = service.id if service else page["service_id"] if page else False
        Track.create({
            "visitor_id": self.id, "url": False, "visit_datetime": now, "sv_action": action, "sv_path": path,
            "sv_kind": page["kind"] if page else False, "sv_model": model or (page["model"] if page else False),
            "sv_res_id": res_id or (page["id"] if page else False), "sv_service_id": service_id, "sv_visit": self.visit_count,
        })
        if service_id and (service or not self.sv_service_id):
            self.sv_service_id = service_id
        self._sv_rescore()

    # ------------------------------------------------------------------
    # Interest
    # ------------------------------------------------------------------

    def _sv_facts(self):
        """{visitor: [(points, code, detail)]}. The points and the reasons shown to the owner come from here."""
        Track = self.env["website.track"].sudo()
        pages, actions, contact = {}, {}, set()
        for visitor, action, kind, service, count in Track._read_group(
                [("visitor_id", "in", self.ids)], ["visitor_id", "sv_action", "sv_kind", "sv_service_id"], ["__count"]):
            if action:
                actions.setdefault(visitor.id, set()).add(action)
            elif kind == "service" and service:
                pages.setdefault(visitor.id, {})[service] = count
            elif kind in ("contact", "help"):
                contact.add(visitor.id)
        result = {}
        for visitor in self:
            facts = []
            read = sorted(pages.get(visitor.id, {}).items(), key=lambda line: (line[0] == visitor.sv_service_id, line[1]), reverse=True)
            for position, (service, count) in enumerate(read[:3]):
                facts.append((10 + (15 if count > 1 and not position else 0), "service", (service, count)))
            if visitor.id in contact:
                facts.append((10, "contact", None))
            facts += [(points, action, None) for action, points in ACTION_POINTS.items() if action in actions.get(visitor.id, ())]
            if visitor.visit_count > 1:
                facts.append((min(10 * (visitor.visit_count - 1), 20), "visits", visitor.visit_count))
            if visitor.sv_seconds >= 180:
                facts.append((10, "time", visitor.sv_seconds // 60))
            result[visitor] = facts
        return result

    def _sv_rescore(self, returned_to=False):
        """Add up the visit. ``returned_to``: the service page a new visit began with or reached first."""
        totals = {visitor: (seconds or 0, views) for visitor, seconds, views in self.env["website.track"].sudo()._read_group(
            [("visitor_id", "in", self.ids), ("url", "!=", False)], ["visitor_id"], ["sv_seconds:sum", "__count"])}
        for visitor in self.sudo():
            visitor.sv_seconds, visitor.sv_views = totals.get(visitor, (0, 0))
        for visitor, facts in self.sudo()._sv_facts().items():
            score = min(sum(points for points, _code, _detail in facts), 100)
            was_hot = visitor.sv_level == "hot"
            visitor.write({"sv_score": score, "sv_level": "hot" if score >= HOT else "warm" if score >= WARM else "cold"})
            if visitor.sv_own:
                continue
            if returned_to and visitor.sv_known:
                visitor._sv_tell("return")
            elif visitor.sv_level == "hot" and not was_hot:
                visitor._sv_tell("hot")

    @api.depends("sv_score", "visit_count", "sv_service_id")
    @api.depends_context("lang")
    def _compute_sv_reason(self):
        facts = self._sv_facts()
        for visitor in self:
            lines = []
            for points, code, detail in facts.get(visitor, []):
                if code == "service":
                    service, count = detail
                    name = service.sudo().name
                    text = _("Read \"%(page)s\" %(count)s times", page=name, count=count) if count > 1 else _("Read \"%s\"", name)
                elif code == "visits":
                    text = _("Came back: %s visits", detail)
                elif code == "time":
                    text = _("Spent %s minutes on the website", detail)
                elif code == "contact":
                    text = _("Opened the contact or support page")
                else:
                    text = dict(self.env["website.track"]._fields["sv_action"]._description_selection(self.env))[code]
                lines.append((points, text))
            ordered = sorted(lines, key=lambda line: -line[0])
            visitor.sv_reason = " · ".join(text for _points, text in ordered[:4]) or _("Only looked around")
            visitor.sv_points = self.env["ir.qweb"]._render("sameh_visitors.points", {"lines": ordered}) if ordered else False

    @api.depends("sv_last_track_id")
    @api.depends_context("lang")
    def _compute_sv_topics(self):
        names = {"industry": "sv_industry", "project": "sv_project", "article": "sv_article"}
        for visitor in self:
            for kind, name in names.items():
                visitor[name] = self.env["website.track"].search([
                    ("visitor_id", "=", visitor.id), ("sv_kind", "=", kind), ("sv_action", "=", False)], limit=1).sv_title

    @api.depends("sv_seconds")
    def _compute_sv_time(self):
        for visitor in self:
            visitor.sv_time = "%d:%02d" % divmod(visitor.sv_seconds, 60) if visitor.sv_seconds else False

    def _compute_sv_chat(self):
        Conversation = self.env["sameh.ai.conversation"].sudo() if "sameh.ai.conversation" in self.env else None
        for visitor in self:
            visitor.sv_chat = False
            if Conversation is not None:
                ids = visitor.website_track_ids.filtered(lambda track: track.sv_model == Conversation._name).mapped("sv_res_id")
                visitor.sv_chat = "\n".join(
                    line for conversation in Conversation.browse(ids).exists() for line in conversation._summary()) or False

    # ------------------------------------------------------------------
    # The person and the lead. The lead is the only pipeline: the follow-up
    # column of a visitor is read from it and written to it.
    # ------------------------------------------------------------------

    def _sv_lead(self):
        """The lead to work on: an open one first, then the newest."""
        self.ensure_one()
        return self.sudo().with_context(active_test=False).lead_ids.sorted(
            lambda lead: (lead.won_status == "pending", bool(lead.phone_sanitized), lead.id), reverse=True)[:1].with_env(self.env)

    @api.depends("partner_id", "lead_ids")
    def _compute_sv_known(self):
        for visitor in self:
            visitor.sv_known = bool(visitor.partner_id or visitor.with_context(active_test=False).lead_ids)

    @api.depends("partner_id.name", "lead_ids.contact_name", "country_id")
    def _compute_display_name(self):
        super()._compute_display_name()
        for visitor in self:
            if not visitor.partner_id:
                lead = visitor._sv_lead().sudo()
                name = lead.contact_name or lead.partner_name or lead.partner_id.name
                visitor.display_name = name or _("Visitor %s", visitor.id)

    @api.depends("partner_id", "lead_ids.sv_contact_state", "lead_ids.contact_name")
    def _compute_sv_contact(self):
        for visitor in self:
            lead = visitor._sv_lead().sudo()
            visitor.sv_person = visitor.partner_id.name or lead.contact_name or lead.partner_name or lead.partner_id.name
            visitor.sv_contact_state = lead.sv_contact_state or "none"

    @api.depends("sv_score", "lead_ids.stage_id", "lead_ids.stage_id.sv_stage", "lead_ids.active", "lead_ids.won_status", "lead_ids.sv_contacted")
    def _compute_sv_stage(self):
        for visitor in self:
            lead = visitor._sv_lead().sudo()
            if not lead:
                visitor.sv_stage = "interested" if visitor.sv_score >= WARM else "new"
            elif lead.won_status in ("won", "lost"):
                visitor.sv_stage = lead.won_status
            else:
                stage = lead.stage_id.sv_stage or "interested"
                visitor.sv_stage = "contacted" if stage == "interested" and lead.sv_contacted else stage

    def _inverse_sv_stage(self):
        for visitor in self:
            target = visitor.sv_stage
            lead = visitor._sv_lead()
            if target == "new" or not lead and target == "interested":
                raise UserError(_("New and Interested follow the score of the visitor. Move the card further when you know the person."))
            lead = lead or visitor._sv_make_lead()
            if target == "won":
                lead.action_set_won()
            elif target == "lost":
                lead.action_set_lost()
            else:
                if not lead.active:
                    lead.action_unarchive()
                stage = self.env["crm.stage"].search([
                    ("sv_stage", "=", target), ("team_ids", "in", [False] + lead.team_id.ids)], limit=1)
                if not stage:
                    raise UserError(_("No CRM stage is set for this column. Choose it on the stage, in the field Visitor Follow-up."))
                lead.write({"stage_id": stage.id, **({"sv_contacted": False} if target == "interested" else {})})

    def _sv_make_lead(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_("This visitor is still anonymous. A follow-up starts when the person leaves a name, a number or an email address."))
        partner = self.sudo().partner_id
        lead = self.env["crm.lead"].create({
            "name": " - ".join(filter(None, [self.sv_service_id.name, partner.name])),
            "partner_id": partner.id, "ss_service_id": self.sv_service_id.id, "lang_id": self.lang_id.id,
            "sg_source_class": self.sv_source_class, "sg_referrer_host": self.sv_source_host, "sg_landing_page": self.sv_landing,
        })
        self.sudo().lead_ids = [(4, lead.id)]
        return lead

    def action_sv_lead(self):
        self.ensure_one()
        lead = self._sv_lead() or self._sv_make_lead()
        return {"type": "ir.actions.act_window", "res_model": "crm.lead", "res_id": lead.id, "views": [(False, "form")]}

    def action_sv_whatsapp(self):
        self.ensure_one()
        lead = self._sv_lead()
        if not lead:
            raise UserError(_("This visitor did not leave a number."))
        return lead.with_context(sv_visitor_id=self.id).action_sv_whatsapp()

    def action_sv_own(self):
        """Left out from now on. The browser itself is marked when the owner opens the website signed in."""
        for visitor in self:
            visitor.sudo().sv_own = not visitor.sv_own

    # ------------------------------------------------------------------
    # Telling the owner
    # ------------------------------------------------------------------

    def _sv_tell(self, why):
        self.ensure_one()
        now = fields.Datetime.now()
        website = self.website_id
        if not website.sv_notify or (self.sv_notified and self.sv_notified > now - timedelta(hours=NOTIFY_HOURS)):
            return
        if self.search_count([("sv_notified", ">", now - timedelta(hours=1))]) >= NOTIFY_PER_HOUR:
            return
        self.sv_notified = now
        lead = self._sv_lead().sudo()
        users = lead.user_id or website._sv_owner_users()
        for user in users:
            visitor = self.with_context(lang=user.lang or "en_US", tz=user.tz)
            title = visitor.env._("%s is back", visitor.display_name) if why == "return" else visitor.env._("Hot visitor: %s", visitor.display_name)
            text = visitor.env._("Service: %(service)s. %(reason)s", service=visitor.sv_service_id.name or "-", reason=visitor.sv_reason)
            user._bus_send("simple_notification", {"title": title, "message": text, "type": "info", "sticky": True})
            if lead and lead.active and lead.won_status == "pending" and user == (lead.user_id or users[0]):
                open_ones = lead.activity_ids.filtered(lambda activity: activity.summary == title)
                if not open_ones:
                    lead.with_context(lang=user.lang, mail_activity_quick_update=True).activity_schedule(
                        "mail.mail_activity_data_todo", fields.Date.context_today(visitor), summary=title, note=text, user_id=user.id)

    @api.model
    def _sv_country_of_browser(self):
        """The country chosen first in the number field: GeoIP, else the time zone Odoo already has in its cookie."""
        country_id, _city = self._sv_place()
        if country_id:
            return self.env["res.country"].browse(country_id)
        zone = request.cookies.get("tz")
        codes = [code for code, zones in pytz.country_timezones.items() if zone in zones] if zone else []
        return self.env["res.country"].sudo().search([("code", "in", codes)], limit=1) if len(codes) == 1 else self.env["res.country"]
