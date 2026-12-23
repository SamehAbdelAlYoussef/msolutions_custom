import re
import unicodedata
from urllib.parse import urlsplit

from odoo import _, api, fields, models
from odoo.addons.website.tools import text_from_html
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools.translate import html_translate

from ..webp import WebpImage

SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
HEADING_RE = re.compile(r"<h([23])((?:\s[^<>]*)?)>(.*?)</h\1\s*>", re.S | re.I)
ID_RE = re.compile(r"""\sid\s*=\s*["']([^"']+)["']""", re.I)
WORDS_PER_MINUTE = 200


def heading_anchor(text):
    """ "How to fix it?" -> "how-to-fix-it". Arabic letters are kept."""
    text = unicodedata.normalize("NFKC", text or "").lower()
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", "-", text).strip("-")[:60].strip("-") or "section"


def add_heading_ids(content):
    """Give every h2/h3 an id. Ids that are already there never change, so
    links to a section keep working after the title is edited or translated."""
    if not content or not isinstance(content, str):
        return content
    used = set(ID_RE.findall(content))

    def replace(match):
        level, attributes, inner = match.groups()
        text = text_from_html(inner, True).strip()
        if ID_RE.search(attributes) or not text:
            return match.group(0)
        base = anchor = heading_anchor(text)
        number = 2
        while anchor in used:
            anchor = "%s-%d" % (base, number)
            number += 1
        used.add(anchor)
        return '<h%s%s id="%s">%s</h%s>' % (level, attributes, anchor, inner, level)

    return type(content)(HEADING_RE.sub(replace, str(content)))


def get_toc(content):
    result = []
    for level, attributes, inner in HEADING_RE.findall(str(content or "")):
        anchor = ID_RE.search(attributes)
        text = " ".join(text_from_html(inner, True).split())
        if anchor and text:
            result.append({"level": int(level), "id": anchor.group(1), "text": text})
    return result


def reading_minutes(content):
    words = len(text_from_html(str(content or ""), True).split())
    return max(1, round(words / WORDS_PER_MINUTE))


class SamehKeywordMixin(models.AbstractModel):
    _name = "sameh.keyword.mixin"
    _description = "Target keywords of a page"

    focus_keyword = fields.Char(
        translate=True, help="The one search phrase this page should answer. Use it on one page only.")
    secondary_keywords = fields.Char(translate=True, help="Separate them with commas.")
    search_intent = fields.Selection([
        ("informational", "Informational: wants to learn"),
        ("commercial", "Commercial: compares options"),
        ("transactional", "Transactional: ready to ask or buy"),
    ])


class SamehPageMixin(models.AbstractModel):
    _name = "sameh.page.mixin"
    _description = "Public page with its own address"
    _inherit = [
        "image.mixin",
        "website.seo.metadata",
        "website.published.multi.mixin",
        "website.searchable.mixin",
    ]
    _ss_base_path = "/"

    name = fields.Char(required=True, translate=True)
    slug = fields.Char(
        "Address", required=True, copy=False, index=True,
        compute="_compute_slug", store=True, readonly=False, precompute=True,
        help="Last part of the page address. Small Latin letters, digits and hyphens.")
    h1 = fields.Char("Page Heading", translate=True, help="Shown at the top of the page. The name is used when empty.")
    summary = fields.Text(translate=True)
    # The sizes of image.mixin, stored as WebP and really resized.
    image_1920 = WebpImage("Image", max_width=1920, max_height=1920)
    image_1024 = WebpImage("Image 1024", related="image_1920", max_width=1024, max_height=1024, store=True)
    image_512 = WebpImage("Image 512", related="image_1920", max_width=512, max_height=512, store=True)
    image_256 = WebpImage("Image 256", related="image_1920", max_width=256, max_height=256, store=True)
    image_128 = WebpImage("Image 128", related="image_1920", max_width=128, max_height=128, store=True)
    image_alt = fields.Char("Image Description", translate=True, help="What the image shows. The name is used when empty.")
    body = fields.Html(translate=html_translate, sanitize=False)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    _slug_uniq = models.Constraint("UNIQUE(slug)", "Another page already uses this address.")

    @api.depends("name")
    def _compute_slug(self):
        for record in self:
            if not record.slug and record.name:
                text = unicodedata.normalize("NFKD", record.name).encode("ascii", "ignore").decode()
                base = slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "page"
                number = 2
                while self.with_context(active_test=False).sudo().search_count([("slug", "=", slug)], limit=1):
                    slug = "%s-%d" % (base, number)
                    number += 1
                record.slug = slug

    @api.constrains("slug")
    def _check_slug(self):
        for record in self:
            if not SLUG_RE.fullmatch(record.slug or ""):
                raise ValidationError(_("Use only small Latin letters, digits and single hyphens in the address."))

    @api.depends("slug")
    def _compute_website_url(self):
        for record in self:
            record.website_url = "%s/%s" % (self._ss_base_path, record.slug) if record.slug else "#"

    def _ss_srcset(self, *sizes):
        """The picture in several widths, for the srcset of an img tag."""
        self.ensure_one()
        website = self.env["website"]
        return ", ".join("%s %dw" % (website.image_url(self, "image_%d" % size), size) for size in sizes)

    def _ss_shrink_images(self):
        """Store again, as WebP in every size, what was saved before that existed."""
        for record in self.with_context(active_test=False, bin_size=False).search([("image_1920", "!=", False)]):
            record.image_1920 = record.image_1920

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("body"):
                vals["body"] = add_heading_ids(vals["body"])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("body"):
            vals = dict(vals, body=add_heading_ids(vals["body"]))
        old = {record: record.website_url for record in self} if "slug" in vals else {}
        result = super().write(vals)
        for record, url in old.items():
            record._ss_redirect_from(url)
        return result

    def _ss_redirect_from(self, old_url):
        """Keep the old address working after a change (permanent redirect)."""
        self.ensure_one()
        if not self.is_published or old_url in ("#", self.website_url):
            return
        Rewrite = self.env["website.rewrite"].sudo()
        # The new address may itself be the source of an older redirect.
        Rewrite.search([("url_from", "=", self.website_url), ("redirect_type", "in", ("301", "302"))]).unlink()
        Rewrite.create({
            "name": self.name,
            "url_from": old_url,
            "url_to": self.website_url,
            "redirect_type": "301",
            "website_id": self.website_id.id,
        })

    def _default_website_meta(self):
        meta = super()._default_website_meta()
        title = self.h1 or self.name
        summary = self.summary or ""
        meta["default_opengraph"].update({"og:title": title, "og:description": summary})
        meta["default_twitter"].update({"twitter:title": title, "twitter:description": summary})
        meta["default_meta_description"] = summary
        if self.image_1920:
            image = self.env["website"].image_url(self, "image_1024")
            meta["default_opengraph"]["og:image"] = meta["default_twitter"]["twitter:image"] = image
        return meta

    def _ss_published(self):
        """The records of ``self`` a visitor may see, in their normal order."""
        website = self.env["website"].get_current_website()
        return self.browse(self.sudo().ids).sudo(False).search(
            Domain("id", "in", self.sudo().ids)
            & Domain("is_published", "=", True)
            & Domain(website.website_domain())
        ) if self else self

    @api.model
    def _search_get_detail(self, website, order, options):
        with_description = options["displayDescription"]
        search_fields = ["name", "h1", "summary", "body"]
        fetch_fields = ["name", "website_url"]
        mapping = {
            "name": {"name": "name", "type": "text", "match": True},
            "website_url": {"name": "website_url", "type": "text", "truncate": False},
        }
        if with_description:
            fetch_fields.append("summary")
            mapping["description"] = {"name": "summary", "type": "text", "match": True}
        domain = [website.website_domain()]
        if not self.env.user.has_group("website.group_website_designer"):
            domain.append([("is_published", "=", True)])
        return {
            "model": self._name,
            "base_domain": domain,
            "search_fields": search_fields,
            "fetch_fields": fetch_fields,
            "mapping": mapping,
            "icon": "fa-file-text-o",
            "order": "sequence, id",
        }


def is_safe_url(url):
    """Only complete web addresses: no javascript:, no user:password@, no spaces."""
    if not url or re.search(r"[\s<>\"'\\]", url):
        return False
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 raises ValueError on a bad port
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname) and "@" not in parts.netloc
