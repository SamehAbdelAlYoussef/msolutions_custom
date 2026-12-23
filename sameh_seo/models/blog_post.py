import re

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.addons.website.tools import text_from_html
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from .seo_mixins import add_heading_ids, get_toc, is_safe_url, reading_minutes

# Covers that ship with sameh_content; each has a file of 800 and one of 1200 pixels.
OWN_COVER = re.compile(r"/sameh_content/static/src/img/posts/[a-z0-9-]+(?<!-800)(?<!-1200)\.webp")

class BlogPost(models.Model):
    _name = "blog.post"
    _inherit = ["blog.post", "sameh.keyword.mixin"]

    pillar_post_id = fields.Many2one(
        "blog.post", "Pillar Article", index="btree_not_null", ondelete="set null",
        domain="[('pillar_post_id', '=', False), ('id', '!=', id)]",
        help="The main guide of the topic this article belongs to. Leave empty on the guide itself.")
    cluster_post_ids = fields.One2many("blog.post", "pillar_post_id", "Supporting Articles")
    related_service_ids = fields.Many2many(
        "sameh.service", "sameh_blog_post_service_rel", "post_id", "service_id", "Related Services")
    related_post_ids = fields.Many2many(
        "blog.post", "sameh_blog_post_related_rel", "post_id", "related_id", "Related Articles",
        help="When empty, articles of the same topic are shown, then articles with the same tags.")
    last_reviewed_date = fields.Date("Last Reviewed", help="Shown on the article. Change it only after a real review.")
    cover_alt = fields.Char("Cover Description", translate=True, help="What the cover image shows. The title is used when empty.")
    canonical_url = fields.Char(
        "Original Address",
        help="Only when this article was first published elsewhere: full address of the original.")
    reading_time = fields.Integer("Reading Time (min)", compute="_compute_reading_time")
    link_suggestions = fields.Html(compute="_compute_link_suggestions", sanitize=False)

    @api.depends("content")
    @api.depends_context("lang")
    def _compute_reading_time(self):
        for post in self:
            post.reading_time = reading_minutes(post.content)

    @api.constrains("canonical_url")
    def _check_canonical_url(self):
        for post in self:
            if post.canonical_url and not is_safe_url(post.canonical_url):
                raise ValidationError(_("The original address must be a full http or https address."))

    @api.constrains("pillar_post_id")
    def _check_pillar_post_id(self):
        for post in self:
            if post.pillar_post_id and (post.pillar_post_id.pillar_post_id or post.cluster_post_ids):
                raise ValidationError(_("A topic has two levels only: one guide and its supporting articles."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("content"):
                vals["content"] = add_heading_ids(vals["content"])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("content"):
            vals = dict(vals, content=add_heading_ids(vals["content"]))
        return super().write(vals)

    # ------------------------------------------------------------------
    # Used by the page
    # ------------------------------------------------------------------

    @api.model
    def _ss_visible(self, domain, limit=None, pillars_first=False):
        """Articles a visitor can open now: published and not scheduled."""
        website = self.env["website"].get_current_website()
        posts = self.sudo(False).search(
            Domain(domain)
            & Domain("is_published", "=", True)
            & Domain("post_date", "<=", fields.Datetime.now())
            & Domain(website.website_domain()),
            order="post_date DESC, id DESC",
        )
        if pillars_first:
            posts = posts.sorted(lambda post: bool(post.sudo().pillar_post_id))
        return posts[:limit] if limit else posts

    def _ss_filter_visible(self):
        return self._ss_visible([("id", "in", self.sudo().ids)]) if self else self

    def _ss_cover_url(self):
        """Address of the cover image, or False."""
        self.ensure_one()
        found = re.search(r"url\(['\"]?(.+?)['\"]?\)", super()._get_background() or "")
        return found.group(1) if found else False

    def _ss_cover_srcset(self):
        """Smaller files of a cover that ships with the content module, or None."""
        cover = self._ss_cover_url() or ""
        if not OWN_COVER.fullmatch(cover):
            return None
        return "%s-800.webp 800w, %s-1200.webp 1200w" % (cover[:-5], cover[:-5])

    def _get_background(self, height=None, width=None):
        """Odoo asks for a small picture in lists; ours are files with two smaller sizes."""
        result = super()._get_background(height=height, width=width)
        found = re.search(r"url\(['\"]?(.+?)['\"]?\)", result or "")
        # Editors get the original: the website editor stores the address it finds here.
        if found and OWN_COVER.fullmatch(found.group(1)) and self.env.user._is_public():
            size = 800 if width and int(width) <= 800 else 1200
            return result.replace(".webp", "-%d.webp" % size)
        return result

    @api.model
    def _ss_by_key(self, key):
        """The published article whose address starts with ``key``."""
        return self._ss_visible([("seo_name", "=", key)], limit=1)

    def _ss_toc(self):
        self.ensure_one()
        return get_toc(self.content)

    def _ss_cluster(self):
        """(guide, supporting articles) of the topic, or empty records."""
        self.ensure_one()
        pillar = self.sudo().pillar_post_id or (self if self.sudo().cluster_post_ids else self.browse())
        if not pillar:
            return self.browse(), self.browse()
        posts = self._ss_visible([("pillar_post_id", "=", pillar.id)])
        return pillar._ss_filter_visible(), posts.sorted("id")

    def _ss_related_posts(self, limit=3):
        self.ensure_one()
        me = self.sudo()
        manual = me.related_post_ids._ss_filter_visible() - self
        if manual:
            return manual[:limit]
        found = self.browse()
        domains = []
        pillar = me.pillar_post_id or me
        domains.append([("pillar_post_id", "=", pillar.id)])
        if me.tag_ids:
            domains.append([("tag_ids", "in", me.tag_ids.ids)])
        domains.append([("blog_id", "=", me.blog_id.id)])
        for domain in domains:
            if len(found) < limit:
                found |= self._ss_visible(Domain(domain) & Domain("id", "not in", (self | found).ids), limit - len(found))
        return found

    # ------------------------------------------------------------------
    # Help for the writer (backend form)
    # ------------------------------------------------------------------

    @api.depends("content", "pillar_post_id", "related_service_ids", "focus_keyword")
    @api.depends_context("lang")
    def _compute_link_suggestions(self):
        services = self.env["sameh.service"].search([("is_published", "=", True)])
        posts = self._ss_visible([])
        for post in self:
            html = str(post.content or "")
            text = " ".join(text_from_html(html, True).split()).casefold()
            rows = []
            for target in [*services, *posts]:
                if target == post._origin or target.website_url in html:
                    continue
                reason = None
                if target._name == "blog.post" and target == post.pillar_post_id:
                    reason = _("the guide of this topic is not linked yet")
                elif target._name == "sameh.service" and target in post.related_service_ids._origin:
                    reason = _("related service that is not linked yet")
                else:
                    phrases = [target.focus_keyword, *(target.secondary_keywords or "").split(",")]
                    if target._name == "sameh.service":
                        phrases.append(target.name)
                    for phrase in phrases:
                        phrase = " ".join((phrase or "").split())
                        if len(phrase) > 3 and re.search(r"(?<!\w)%s(?!\w)" % re.escape(phrase.casefold()), text):
                            reason = _('the text mentions "%s"', phrase)
                            break
                if reason:
                    rows.append(Markup('<li><strong>%s</strong> <code>%s</code>: %s</li>') % (
                        target.name, target.website_url, reason))
            post.link_suggestions = Markup("<ul>%s</ul>") % Markup("").join(rows[:12]) if rows else False
