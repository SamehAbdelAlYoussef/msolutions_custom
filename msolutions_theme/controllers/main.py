# -*- coding: utf-8 -*-
"""Public self-service signup → provisions a SaaS tenant.

The web tier (odoo_web) cannot create databases by design; it only queues the
tenant (state='provisioning') and nudges the provisioning cron, which runs in
the worker as odoo_provision and clones the plan template in ~1s. The browser
then polls /ms/signup/status until the tenant is active and shows the URL +
one-time credentials (guarded to the session that created it).

Abuse protection (per the owner's choice: rate-limit + simple guard):
  * honeypot field,
  * in-memory per-IP cooldown,
  * a global cap on concurrent provisions,
  * one pending signup per browser session.
"""
import logging
import re
import time

from odoo import Command, fields, http
from odoo.http import request

_logger = logging.getLogger(__name__)

# Same rule as saas.tenant: a db name AND a DNS label.
_NAME_RE = re.compile(r"^[a-z][a-z0-9]{2,30}$")
_RESERVED = {
    "postgres", "template0", "template1", "odoo", "root",
    "www", "mail", "smtp", "imap", "webmail", "ns1", "ns2",
    "api", "app", "cdn", "static", "assets",
    "admin", "manage", "saas", "msolutions",
}

# Website plan key (data-plan on the pricing card) -> plan XML id. Anything not
# listed here falls back to the Basic plan, as before.
_PLAN_BY_KEY = {
    "furniture": "msolutions_saas.plan_furniture",
    "agriculture": "msolutions_saas.plan_agriculture",
}

_IP_COOLDOWN_S = 300          # one signup per IP per 5 minutes
_MAX_CONCURRENT_PROVISION = 3  # global safety cap
_last_signup_by_ip = {}        # in-memory; per-worker, resets on restart (fine)


def _err(msg):
    return {"ok": False, "error": msg}


class MsSignup(http.Controller):

    @http.route("/ms/signup", type="json", auth="public", methods=["POST"], website=True)
    def signup(self, **kw):
        # 1) Honeypot — real users never fill this hidden field.
        if (kw.get("company_url") or "").strip():
            return _err(request.env._("The request could not be sent."))

        company = (kw.get("company") or "").strip()
        activity = (kw.get("activity") or "").strip()
        subdomain = (kw.get("subdomain") or "").strip().lower()
        email = (kw.get("email") or "").strip()
        phone = (kw.get("phone") or "").strip()
        package = (kw.get("package") or "").strip()

        if not company:
            return _err(request.env._("Please write the company name."))
        if not _NAME_RE.match(subdomain):
            return _err(request.env._("System address: 3 to 31 small English letters and digits, starting with a letter."))
        if subdomain in _RESERVED:
            return _err(request.env._("This address is reserved. Choose another one."))

        # 2) Per-IP cooldown.
        ip = request.httprequest.remote_addr or "?"
        now = time.time()
        if now - _last_signup_by_ip.get(ip, 0) < _IP_COOLDOWN_S:
            return _err(request.env._("You sent a request a moment ago. Try again in a few minutes."))

        Tenant = request.env["saas.tenant"].sudo()

        # 3) Global concurrency cap.
        if Tenant.search_count([("state", "=", "provisioning")]) >= _MAX_CONCURRENT_PROVISION:
            return _err(request.env._("Other systems are being created right now. Try again in a minute."))

        # 4) Uniqueness (tenant record + an actual database of that name).
        if Tenant.search_count([("name", "=", subdomain)]):
            return _err(request.env._("This address is already taken. Choose another one."))

        plan_key = (kw.get("plan") or "").strip()
        # sudo: the visitor is the public user, who cannot read saas.plan.
        plan = (request.env.ref(
            _PLAN_BY_KEY.get(plan_key, "msolutions_saas.plan_basic"),
            raise_if_not_found=False,
        ) or request.env.ref("msolutions_saas.plan_basic", raise_if_not_found=False))
        plan = plan.sudo() if plan else plan
        try:
            tenant = Tenant.create({
                "name": subdomain,
                "company_name": company,
                "plan_id": plan.id if plan else False,
                # Website signups start on the free trial (small container,
                # 15 days); staff move them to Active from the Trial list.
                "is_active_customer": False,
                "trial_end": Tenant._trial_deadline(),
            })
            if tenant._database_exists():
                tenant.unlink()
                return _err(request.env._("A system with this address already exists. Choose another one."))
            # Queue it (same effect as action_provision, without the dev-group gate).
            tenant.write({
                "state": "provisioning",
                "error_message": False,
                "state_since": fields.Datetime.now(),
            })
            invoice = self._create_invoice(plan, company, email, phone, subdomain)
            tenant._log(
                "provision_queued",
                "public signup — company=%s | activity=%s | email=%s | phone=%s | package=%s | plan=%s | invoice=%s | ip=%s"
                % (company, activity, email, phone, package,
                   plan.name if plan else "-", invoice.name if invoice else "-", ip),
            )
            request.env.cr.commit()  # make it visible to the worker before we nudge it
        except Exception as e:  # noqa: BLE001
            _logger.exception("public signup failed")
            request.env.cr.rollback()
            return _err(request.env._("The system could not be created. Try again later."))

        # 5) Nudge the provisioning cron so it runs within seconds, not up to 1 min.
        try:
            cron = request.env.ref("msolutions_saas.cron_process_tenants", raise_if_not_found=False)
            if cron:
                cron.sudo()._trigger()
        except Exception:  # noqa: BLE001
            pass  # the periodic cron will still pick it up

        _last_signup_by_ip[ip] = now
        request.session["ms_tenant_id"] = tenant.id
        return {"ok": True, "subdomain": subdomain}

    def _create_invoice(self, plan, company, email, phone, subdomain):
        """Draft customer invoice for the plan's monthly price.

        Best effort: a billing problem must never block the signup, so it runs
        in a savepoint and returns None on any failure. Plans with no price
        (the legacy ones) create no invoice.
        """
        env = request.env
        if not plan or not plan.price or "account.move" not in env:
            return None
        try:
            with env.cr.savepoint():
                Partner = env["res.partner"].sudo()
                partner = Partner.search([("email", "=ilike", email)], limit=1) if email else Partner
                if not partner:
                    partner = Partner.create({
                        "name": company,
                        "email": email or False,
                        "phone": phone or False,
                        "company_type": "company",
                    })
                return env["account.move"].sudo().create({
                    "move_type": "out_invoice",
                    "partner_id": partner.id,
                    "invoice_line_ids": [Command.create({
                        "name": "اشتراك شهري — %s (%s)" % (plan.name, subdomain),
                        "quantity": 1,
                        "price_unit": plan.price,
                    })],
                })
        except Exception:  # noqa: BLE001
            _logger.exception("signup invoice failed for plan %s", plan.name)
            return None

    @http.route("/ms/signup/status", type="json", auth="public", methods=["POST"], website=True)
    def status(self, **kw):
        tid = request.session.get("ms_tenant_id")
        if not tid:
            return _err(request.env._("No system is being created."))
        t = request.env["saas.tenant"].sudo().browse(tid)
        if not t.exists():
            return _err(request.env._("The system could not be found."))
        if t.state == "active":
            # One-time reveal to the creating session only.
            return {
                "ok": True, "state": "active",
                "url": t.url, "login": t.admin_login, "password": t.admin_password,
            }
        if t.state == "error":
            return {"ok": True, "state": "error",
                    "error": t.error_message or request.env._("The system could not be completed.")}
        return {"ok": True, "state": t.state}

    # How long after creation the creating browser may still open the new
    # system without a password.
    OPEN_WINDOW_HOURS = 24

    @http.route("/ms/signup/open", type="http", auth="public", methods=["GET"],
                website=True, sitemap=False)
    def open_system(self, **kw):
        """'Open my system' after signup: log the creating browser straight
        into the new system as its admin. A fresh one-time token is minted on
        each click (saas.tenant._autologin_url), so the link never goes stale
        while the customer reads the credentials. Only the session that
        created the system, within OPEN_WINDOW_HOURS, gets this; anyone else
        lands on the normal login page."""
        tid = request.session.get("ms_tenant_id")
        t = request.env["saas.tenant"].sudo().browse(tid).exists() if tid else None
        if not t or t.state != "active":
            return request.redirect("/")
        if t.create_date < fields.Datetime.subtract(
                fields.Datetime.now(), hours=self.OPEN_WINDOW_HOURS):
            return request.redirect(t.url + "/web/login", local=False)
        try:
            url = t._autologin_url()
            t._log("open_autologin", "signup: opened by the creating browser")
        except Exception:  # noqa: BLE001
            _logger.exception("signup one-click open failed for %s", t.name)
            url = t.url + "/web/login"
        return request.redirect(url, local=False)
