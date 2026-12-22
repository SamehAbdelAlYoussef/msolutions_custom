"""One-click login from the SaaS control plane ("Open" on a tenant).

The control plane writes a one-time token into the tenant database
(table saas_autologin_token, outside the ORM so tenant users cannot see it)
and opens <tenant>/saas/autologin?token=...  This route consumes the token
and logs the browser in as the stored user.

Only the SHA-256 of the token is stored. A token works once and for
60 seconds; anything else falls back to the normal login page.
"""
import hashlib
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

TOKEN_TABLE = "saas_autologin_token"


class SaasAutoLogin(http.Controller):

    @http.route("/saas/autologin", type="http", auth="none", methods=["GET"],
                csrf=False, sitemap=False)
    def saas_autologin(self, token=None, **kwargs):
        if not token or len(token) > 128 or not request.db:
            return request.redirect("/web/login")

        cr = request.env.cr
        cr.execute("SELECT to_regclass(%s)", (TOKEN_TABLE,))
        if not cr.fetchone()[0]:
            return request.redirect("/web/login")

        digest = hashlib.sha256(token.encode()).hexdigest()
        # DELETE ... RETURNING makes the token single-use even under
        # two concurrent requests: only one of them gets the row back.
        cr.execute(
            f"DELETE FROM {TOKEN_TABLE} "
            "WHERE token_hash = %s AND expires_at > (now() AT TIME ZONE 'utc') "
            "RETURNING user_id",
            (digest,))
        row = cr.fetchone()
        cr.execute(f"DELETE FROM {TOKEN_TABLE} WHERE expires_at <= (now() AT TIME ZONE 'utc')")
        if not row:
            _logger.warning("SaaS autologin: invalid or expired token on %s", request.db)
            return request.redirect("/web/login")

        user = request.env["res.users"].sudo().browse(row[0]).exists()
        if not user or not user.active or user.share:
            _logger.warning("SaaS autologin: user %s unusable on %s", row[0], request.db)
            return request.redirect("/web/login")

        session = request.session
        session.logout(keep_db=True)
        session["pre_login"] = user.login
        session["pre_uid"] = user.id
        session.finalize(request.env)
        _logger.info("SaaS autologin: %s logged in as %s (uid %s)",
                     request.db, user.login, user.id)
        return request.redirect("/odoo")
