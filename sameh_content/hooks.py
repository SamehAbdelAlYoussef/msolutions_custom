"""Turn the JSON files of ``content/`` into normal, editable records.

A record is created once. After that it belongs to the person who edits the
site: loading again adds what is new and keeps what exists. Even a record
deleted by hand stays deleted. The only texts that reach existing records are
the exact replacements listed in ``corrections.json``.
"""
import base64
import json
import logging
import re
from hashlib import sha256
from html import escape
from pathlib import Path

from lxml import etree
from markupsafe import Markup
from psycopg2.extras import Json

from odoo.addons.sameh_seo.models.seo_mixins import add_heading_ids
from odoo.tools import SQL
from odoo.tools.misc import file_path

_logger = logging.getLogger(__name__)

MODULE = "sameh_content"
LOADED = "sameh_content.loaded"  # system parameter
CORRECTED = "sameh_content.corrected"  # corrections already tried here
CONTENT = Path(__file__).resolve().parent / "content"
SOURCE, ARABIC = "en_US", "ar_001"
TOKEN_RE = re.compile(r"\{\{\s*([a-z]+)\s*:\s*([a-z0-9-]+)\s*\}\}")
LINK_RE = re.compile(r"""<a\b[^>]*?href=(["'])\s*(\{\{[^}]*\}\})\s*\1[^>]*>(.*?)</a>""", re.S)
PAGES = {"home": "/", "services": "/services", "work": "/work", "about": "/about",
         "contact": "/contactus", "blog": "/blog", "countries": "/countries"}
PAGE_NAMES = {
    "about": {"en": "About", "ar": "نبذة عني"},
    "services-index": {"en": "Services", "ar": "الخدمات"},
    "work-index": {"en": "Work", "ar": "الأعمال"},
    "countries-index": {"en": "Countries", "ar": "الدول"},
}
BLOG_INDEX = {
    "website_meta_title": {"en": "Odoo Blog: Support, Development, ERP Guides",
                           "ar": "مدونة أودو: الدعم والتطوير وأدلة ERP"},
    "website_meta_description": {
        "en": "Practical Odoo articles: how to fix common errors, build custom modules, set up e-invoicing and plan an upgrade.",
        "ar": "مقالات عملية عن أودو: حل الأخطاء الشائعة، وبناء الموديولات الخاصة، وإعداد الفوترة الإلكترونية، والتخطيط للترقية."},
}
# One blog per topic: this is the category system Odoo already has.
BLOGS = {
    "support": ({"en": "Odoo Support", "ar": "دعم أودو الفني"},
                {"en": "Common Odoo problems, their causes and how to fix them.",
                 "ar": "مشكلات أودو الشائعة وأسبابها وطريقة حلها."}),
    "dev": ({"en": "Odoo Development", "ar": "تطوير أودو"},
            {"en": "Custom modules, OWL and integrations explained with working examples.",
             "ar": "شرح الموديولات الخاصة وOWL والتكاملات بأمثلة عملية."}),
    "erp": ({"en": "ERP Guides", "ar": "أدلة أنظمة ERP"},
            {"en": "Implementation, e-invoicing and upgrades for business owners.",
             "ar": "التطبيق والفوترة الإلكترونية والترقيات لأصحاب الأعمال."}),
}
BLOG_SEO = {
    "support": {
        "website_meta_title": {
            "en": "Odoo Support Articles: Errors and Their Fixes",
            "ar": "مقالات دعم أودو: الأخطاء الشائعة وحلولها"
        },
        "website_meta_description": {
            "en": "Step by step help for common Odoo problems: slow screens, internal server errors, emails that do not send, access rights and stock value differences.",
            "ar": "خطوات عملية لحل مشاكل أودو الشائعة: بطء الشاشات، وأخطاء الخادم، والبريد الذي لا يُرسل، وصلاحيات الوصول، وفروق قيمة المخزون."
        }
    },
    "dev": {
        "website_meta_title": {
            "en": "Odoo Development Articles with Tested Code",
            "ar": "مقالات تطوير أودو مع كود مجرّب"
        },
        "website_meta_description": {
            "en": "Odoo 19 development explained with working code: a complete custom module, an OWL field widget, the JSON-2 API, and when customization is worth it.",
            "ar": "شرح تطوير أودو 19 مع كود يعمل: موديول مخصص كامل، ومكوّن OWL، وواجهة JSON-2، ومتى يستحق التخصيص تكلفته."
        }
    },
    "erp": {
        "website_meta_title": {
            "en": "ERP Guides: Setup, E-Invoicing and Upgrades",
            "ar": "أدلة ERP: التطبيق والفوترة الإلكترونية والترقية"
        },
        "website_meta_description": {
            "en": "Guides for owners and finance managers: the stages of an ERP project, ZATCA and Egyptian e-invoice setup in Odoo 19, and upgrading from 18 to 19.",
            "ar": "أدلة لأصحاب الأعمال والمديرين الماليين: مراحل مشروع ERP، وإعداد فاتورة الزكاة والفاتورة المصرية في أودو 19، والترقية من 18 إلى 19."
        }
    }
}
WORK_IMAGES = {
    "tatpack": "tatpack.webp", "relief-center": "relief.webp", "taqat-prop": "taqatprop.webp",
    "silkway-tourism": "silkway.webp", "manager-solutions": "msolutions.webp",
}
PERSON = {
    "ss_whatsapp": "201017729427",
    "ss_person_name": {"en": "Sameh Abdelaal", "ar": "سامح عبدالعال"},
    "ss_person_job": {"en": "Odoo Developer & AI Solutions Engineer",
                      "ar": "مطور أودو ومهندس حلول ذكاء اصطناعي"},
}


SAMPLE_ADDRESS = "3575 Fake Buena Vista Avenue"  # in the pages of a new Odoo website
CONTACT_COLUMN = """
<h5>{name}</h5>
<ul class="list-unstyled mb-0 ps-2">
    <li><i class="fa fa-map-marker fa-fw me-2"/><span>{city}</span></li>
    <li><i class="fa fa-whatsapp fa-fw me-2"/><a class="o_force_ltr d-inline-block" href="https://wa.me/201017729427">+20 101 772 9427</a></li>
    <li><i class="fa fa-envelope fa-fw me-2"/><a class="o_force_ltr d-inline-block" href="mailto:samehashraf947@gmail.com">samehashraf947@gmail.com</a></li>
</ul>"""
CONTACT_NAMES = {
    "en": {"name": "Sameh Abdelaal", "city": "Cairo, Egypt"},
    "ar": {"name": "سامح عبدالعال", "city": "القاهرة، مصر"},
}
# page key: {xpath: texts}. Nodes that share an xpath are replaced together.
CONTACT_PAGES = {
    "website.contactus": {
        "//h1": {"en": "Contact me", "ar": "تواصل معي"},
        "//p[hasclass('lead')]": {
            "en": "Tell me what is happening in your Odoo system, or what you want to build. "
                  "The Odoo version and a screenshot help a lot. I answer in Arabic and English.",
            "ar": "أخبرني بما يحدث في نظام أودو لديك أو بما تريد بناءه. "
                  "يساعدني كثيرًا أن تذكر رقم الإصدار وترسل صورة للشاشة. أرد بالعربية والإنجليزية."},
    },
    "website.contactus_thanks": {
        "//h1": {"en": "Thank you", "ar": "شكرًا لك"},
        "//p[hasclass('lead')]": {
            "en": "Your message has arrived. I will read it and reply to you myself.",
            "ar": "وصلت رسالتك. سأقرؤها وأرد عليك بنفسي."},
    },
}
CONTACT_SEO = {
    "website_meta_title": {"en": "Contact an Odoo Developer: Sameh Abdelaal", "ar": "تواصل مع مطور أودو: سامح عبدالعال"},
    "website_meta_description": {
        "en": "Send your Odoo question or project by form, WhatsApp or email. Sameh Abdelaal, Odoo developer in Cairo, works remotely.",
        "ar": "أرسل سؤالك أو مشروعك في أودو عبر النموذج أو واتساب أو البريد. سامح عبدالعال، مطور أودو من القاهرة، يعمل عن بُعد."},
}
BLOG_TITLE = {"en": "Odoo articles and guides", "ar": "مقالات وأدلة أودو"}
BLOG_TITLE_VIEWS = ("website_blog.opt_blog_cover_post_fullwidth_design", "website_blog.opt_blog_cover_post")
IMAGES = Path(__file__).resolve().parent / "static" / "src" / "img"


def post_init_hook(env):
    load_content(env)


def load_content(env, content=None):
    return _Loader(env, Path(content) if content else CONTENT).run()


def blocks_to_html(blocks, lang):
    """HTML pieces, one per block. ``ul`` and ``ol`` wrap neighbours."""
    pieces, open_list = [], None
    for block in blocks:
        tag = block["tag"]
        wanted = {"li": "ul", "oli": "ol"}.get(tag)
        prefix = ""
        if open_list and open_list != wanted:
            prefix += "</%s>" % open_list
        if wanted and open_list != wanted:
            prefix += "<%s>" % wanted
        open_list = wanted
        text = block["en"] if tag == "code" else block[lang]
        if tag == "code":
            html = '<pre class="ss-code" dir="ltr"><code>%s</code></pre>' % escape(text, quote=False)
        elif tag == "quote":
            html = '<blockquote class="ss-quote blockquote"><p>%s</p></blockquote>' % text
        elif tag == "note":
            html = '<div class="ss-note border-start ps-3 my-4" role="note"><p class="mb-0">%s</p></div>' % text
        else:
            html = "<%s>%s</%s>" % ("li" if wanted else tag, text, "li" if wanted else tag)
        pieces.append((prefix, html))
    if open_list:
        pieces.append(("</%s>" % open_list, ""))
    return pieces


class _Loader:

    def __init__(self, env, content):
        self.env = env(context=dict(
            env.context, lang=SOURCE, tracking_disable=True, mail_create_nosubscribe=True,
            mail_create_nolog=True, mail_notrack=True))
        self.content = content
        self.arabic = ARABIC in dict(env["res.lang"].get_installed())
        self.website = env["website"].search([], limit=1)
        self.new = []      # (kind, record, data), only what this run created
        self.counts = {}
        # Odoo forgets the external id of a deleted record, this list does not.
        self.loaded = set(json.loads(env["ir.config_parameter"].sudo().get_param(LOADED, "[]")))

    # -- external ids ---------------------------------------------------

    def xmlid(self, kind, key):
        return "%s_%s" % (kind, key.replace("-", "_"))

    def known(self, kind, key):
        """(True when already loaded once, record or False)"""
        data = self.env["ir.model.data"].sudo().search(
            [("module", "=", MODULE), ("name", "=", self.xmlid(kind, key))], limit=1)
        if not data:
            return self.xmlid(kind, key) in self.loaded, False
        return True, self.env[data.model].with_context(active_test=False).browse(data.res_id).exists()

    def remember(self, kind, key, record):
        self.env["ir.model.data"].sudo().create({
            "module": MODULE, "name": self.xmlid(kind, key),
            "model": record._name, "res_id": record.id, "noupdate": True,
        })
        self.loaded.add(self.xmlid(kind, key))
        self.counts[kind] = self.counts.get(kind, 0) + 1

    # -- texts ----------------------------------------------------------

    def translate(self, record, values):
        """Arabic of the plain text fields, given as {field: {en, ar}}."""
        if not self.arabic:
            return
        for name, pair in values.items():
            if pair and pair.get("ar"):
                record.update_field_translations(name, {ARABIC: pair["ar"]})

    def resolve(self, html, where):
        """Replace the {{type:key}} links. A link that leads nowhere becomes
        plain text, so visitors never meet a broken link."""
        def link(match):
            url = self.url(match.group(2))
            if url:
                return match.group(0).replace(match.group(2), url)
            _logger.warning("sameh_content: %s: unknown link %s, kept as plain text", where, match.group(2))
            return match.group(3)

        def leftover(match):
            _logger.warning("sameh_content: %s: %s is not inside a link, removed", where, match.group(0))
            return ""

        html = TOKEN_RE.sub(leftover, LINK_RE.sub(link, html))
        # Odoo cuts a sentence at every link. This class keeps it in one piece,
        # so Arabic may use another word order without moving the links.
        return html.replace("<a ", '<a class="o_translate_inline" ')

    def url(self, token):
        found = TOKEN_RE.fullmatch(token)
        if not found:
            return None
        kind, key = found.groups()
        if kind == "page":
            return PAGES.get(key)
        if kind not in ("service", "work", "post", "country"):
            return None
        record = self.known(kind, key)[1]
        return record.website_url if record and record.is_published else None

    def write_html(self, record, name, pieces_en, pieces_ar, where):
        """English source plus Arabic, matched term by term per block."""
        field = record._fields[name]
        pieces_en = [(prefix, self.resolve(html, where)) for prefix, html in pieces_en]
        record[name] = Markup(add_heading_ids("\n".join(prefix + html for prefix, html in pieces_en)))
        if not self.arabic:
            return
        terms = {}
        for (_prefix, english), (_prefix2, arabic) in zip(pieces_en, pieces_ar):
            if english.startswith("<pre") or not english:
                continue
            source = field.get_trans_terms(english)
            target = field.get_trans_terms(self.resolve(arabic, where + " (ar)"))
            if len(source) != len(target):
                _logger.warning("sameh_content: %s: Arabic does not match this block, left in English: %s",
                                where, english[:80])
                continue
            terms.update(zip(source, target))
        if terms:
            record.update_field_translations(name, {ARABIC: terms})

    # -- run ------------------------------------------------------------

    def files(self, folder):
        for path in sorted((self.content / folder).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(data, dict) or not data.get("key"):
                    raise ValueError("no key")
            except (OSError, ValueError) as error:
                _logger.error("sameh_content: %s/%s skipped: %s", folder, path.name, error)
                continue
            yield path, data

    def run(self):
        self.setup_website()
        # First pass: the records, so that every address exists.
        for folder, kind, create in (
            ("services", "service", self.create_service), ("work", "work", self.create_work),
            ("pages", "page", self.create_page), ("posts", "post", self.create_post),
            ("countries", "country", self.create_country),
        ):
            for path, data in self.files(folder):
                if self.known(kind, data["key"])[0]:
                    continue
                try:
                    with self.env.cr.savepoint():
                        record = create(data)
                        self.remember(kind, data["key"], record)
                except Exception:
                    self.env.invalidate_all()
                    _logger.exception("sameh_content: %s/%s skipped", folder, path.name)
                    continue
                self.new.append((kind, record, data))
        # Second pass: texts with links, and the relations.
        for kind, record, data in self.new:
            where = "%s %s" % (kind, data["key"])
            try:
                with self.env.cr.savepoint():
                    self.link(kind, record, data, where)
                    self.write_html(record, "content" if kind == "post" else "body",
                                    blocks_to_html(data["blocks"], "en"), blocks_to_html(data["blocks"], "ar"), where)
            except Exception:
                self.env.invalidate_all()
                # Never show a page without its text.
                record.is_published = False
                _logger.exception("sameh_content: %s: the text failed, record left unpublished", where)
        self.env["ir.config_parameter"].sudo().set_param(LOADED, json.dumps(sorted(self.loaded)))
        self.improve_existing()
        if self.counts:
            # Odoo keeps the sitemap for 12 hours, let it list the new pages now.
            self.env["ir.attachment"].sudo().search(
                [("type", "=", "binary"), ("url", "=like", "/sitemap-%.xml")]).unlink()
        _logger.info("sameh_content: created %s", self.counts or "nothing new")
        return self.counts

    # -- parts that also reach records loaded before ----------------------

    def improve_existing(self):
        """Fill what is still empty or still the sample text of Odoo."""
        for step in (self.correct_texts, self.load_images, self.set_authors, self.contact_pages, self.blog_title):
            try:
                with self.env.cr.savepoint():
                    step()
            except Exception:
                self.env.invalidate_all()
                _logger.exception("sameh_content: %s failed, nothing changed", step.__name__)

    def correct_texts(self, corrections=None):
        """Put the changes of corrections.json into records loaded before.

        A change names the exact old text and is made only where that text is
        still there, so what the owner has written stays. Forms of a change:
        old and new text, each language on its own; the same with "together",
        for a whole paragraph: both languages or none; an empty old text fills a
        field that has no value; "insert_before_heading" adds a first paragraph
        when the page still starts with that heading; "unlink" removes a relation and
        "link" adds one.
        Every change is tried once in a database, so nothing comes back after
        the owner has removed it."""
        if corrections is None:
            path = CONTENT.parent / "corrections.json"
            corrections = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        parameters = self.env["ir.config_parameter"].sudo()
        done = set(json.loads(parameters.get_param(CORRECTED, "[]")))
        before, changed = set(done), {}
        for item in corrections:
            mark = sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[:16]
            record = mark not in done and self.known(item["kind"], item["key"])[1]
            if not record:
                continue
            done.add(mark)
            relation = item.get("unlink") or item.get("link")
            if self.correct_relation(record, item) if relation else self.correct_text(record, item):
                changed.setdefault("%s %s" % (item["kind"], item["key"]), []).append(item["field"])
        if done != before:
            parameters.set_param(CORRECTED, json.dumps(sorted(done)))
        if changed:
            self.env.registry.clear_cache()
            _logger.info("sameh_content: texts corrected: %s", ", ".join(
                "%s (%d)" % (where, len(names)) for where, names in changed.items()))
        return changed

    def correct_relation(self, record, item):
        add = bool(item.get("link"))
        target = self.known(*(item.get("link") or item["unlink"]))[1]
        if not target or (target in record[item["field"]]) == add:
            return False
        record[item["field"]] = [(4 if add else 3, target.id)]
        return True

    def correct_text(self, record, item):
        name, where = item["field"], "correction of %s %s" % (item["kind"], item["key"])
        record.flush_recordset([name])
        # Both languages live in one JSON column. Written directly: write()
        # would match the Arabic terms again and could drop some of them.
        column, table = SQL.identifier(name), SQL.identifier(record._table)
        self.env.cr.execute(SQL("SELECT %s FROM %s WHERE id = %s", column, table, record.id))
        old = self.env.cr.fetchone()[0] or {}
        new = dict(old)
        missed = False
        for lang, code in (("en", SOURCE), ("ar", ARABIC)):
            before, after = item[lang]
            if not before:
                if not any(old.values()) and (lang == "en" or self.arabic):
                    new[code] = after
                continue
            value = old.get(code)
            if not value:
                continue
            after = self.resolve(after, where)
            if item.get("insert_before_heading"):
                start = re.match(r"\s*<h2[^>]*>%s</h2>" % re.escape(before), value)
                new[code] = "<p>%s</p>\n%s" % (after, value) if start else value
            else:
                new[code] = value.replace(before, after)
            missed = missed or new[code] == value
        together = item.get("together") or item.get("insert_before_heading")
        if new == old or (together and missed):
            return False
        self.env.cr.execute(SQL(
            "UPDATE %s SET %s = %s, write_date = now() at time zone 'UTC' WHERE id = %s",
            table, column, Json(new), record.id))
        record.invalidate_recordset()
        record.modified([name])
        return True

    def load_images(self, folder=None):
        """images.json: {"services"|"posts": {key: {file, alt_en, alt_ar}}}"""
        folder = folder or IMAGES
        try:
            data = json.loads((folder / "images.json").read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return
        done = 0
        for section, kind in (("services", "service"), ("posts", "post")):
            for key, image in (data.get(section) or {}).items():
                record = self.known(kind, key)[1]
                if not record:
                    continue
                name = str(image.get("file") or "").replace("\\", "/")
                name = name.split("static/src/img/")[-1].lstrip("/")
                path = (folder / name).resolve()
                if not name or not path.is_relative_to(folder.resolve()) or not path.is_file():
                    _logger.warning("sameh_content: image of %s %s not found: %r", kind, key, name)
                    continue
                if kind == "service":
                    if record.image_1920:
                        continue
                    record.image_1920 = base64.b64encode(path.read_bytes())
                    alt = "image_alt"
                else:
                    cover = json.loads(record.cover_properties or "{}")
                    if cover.get("background-image", "none") != "none":
                        continue
                    cover.update({
                        "background-image": "url('/%s/static/src/img/%s')" % (MODULE, name),
                        "resize_class": "o_record_has_cover o_half_screen_height", "opacity": "0",
                    })
                    record.cover_properties = json.dumps(cover)
                    alt = "cover_alt"
                if image.get("alt_en") and not record[alt]:
                    record[alt] = image["alt_en"]
                    self.translate(record, {alt: {"ar": image.get("alt_ar")}})
                done += 1
        if done:
            _logger.info("sameh_content: %d images added", done)

    def set_authors(self):
        """Articles of this module without a real author get the owner."""
        ids = self.env["ir.model.data"].sudo().search(
            [("module", "=", MODULE), ("model", "=", "blog.post")]).mapped("res_id")
        posts = self.env["blog.post"].with_context(active_test=False).browse(ids).exists()
        robot = self.env.ref("base.partner_root")
        wrong = posts.filtered(lambda post: not post.author_id or post.author_id == robot or not post.author_name)
        if wrong:
            author = self.author()
            author.invalidate_recordset(["display_name"])
            wrong.filtered(lambda post: not post.author_id or post.author_id == robot).write({"author_id": author.id})
            # The article page prints a stored copy of the name. Force it: Odoo
            # leaves it empty when the partner is created in the same transaction.
            self.env.add_to_compute(wrong._fields["author_name"], wrong)
            wrong._recompute_recordset(["author_name"])
            wrong.flush_recordset(["author_name"])
            _logger.info("sameh_content: author set on %d articles", len(wrong))

    def website_view(self, website, key):
        """The version of a view this website shows. Writing on the result
        changes this website only, as the website editor does."""
        return self.env["ir.ui.view"].with_context(website_id=website.id, active_test=False).search(
            [("key", "=", key), ("website_id", "in", (False, website.id))], order="website_id", limit=1)

    def write_arch(self, view, arch, terms):
        """Save the English arch, then the Arabic of the new terms."""
        website_id = view.env.context["website_id"]
        key = view.key
        view.write({"arch_db": arch})
        # Odoo may have made a copy for this website: translate that one.
        view = self.website_view(self.env["website"].browse(website_id), key)
        if self.arabic:
            view.update_field_translations("arch_db", {ARABIC: terms})
        return view

    def view_terms(self, english, arabic):
        field = self.env["ir.ui.view"]._fields["arch_db"]
        source, target = (field.get_trans_terms("<div>%s</div>" % text) for text in (english, arabic))
        return dict(zip(source, target)) if len(source) == len(target) else {}

    def contact_pages(self):
        """Replace the sample company of Odoo on the two contact pages."""
        for website in self.env["website"].search([]):
            for key, texts in CONTACT_PAGES.items():
                view = self.website_view(website, key)
                if not view or SAMPLE_ADDRESS not in (view.arch_db or ""):
                    continue
                root = etree.fromstring(view.arch_db)
                terms = {}
                for xpath, pair in texts.items():
                    xpath = re.sub(r"hasclass\('([\w-]+)'\)", r"contains(concat(' ', @class, ' '), ' \1 ')", xpath)
                    nodes = root.xpath(xpath)
                    if not nodes:
                        continue
                    for node in nodes[1:]:
                        node.getparent().remove(node)
                    for child in list(nodes[0]):
                        nodes[0].remove(child)
                    nodes[0].text = pair["en"]
                    terms[pair["en"]] = pair["ar"]
                address = next(node for node in root.iter("span") if (node.text or "").strip() == SAMPLE_ADDRESS)
                column = address.getparent().getparent().getparent()
                for child in list(column):
                    column.remove(child)
                english, arabic = (CONTACT_COLUMN.format(**CONTACT_NAMES[lang]) for lang in ("en", "ar"))
                for child in etree.fromstring("<div>%s</div>" % english):
                    column.append(child)
                terms.update(self.view_terms(english, arabic))
                view = self.write_arch(view, etree.tostring(root, encoding="unicode"), terms)
                _logger.info("sameh_content: sample company replaced on %s", key)
            # The search texts on their own: the page may have been replaced earlier.
            view = self.website_view(website, "website.contactus")
            sample = (False, "", "This is the contact us page of the website")
            if view and not view.website_meta_title and view.website_meta_description in sample:
                view = view.with_context(website_id=website.id)
                view.write({name: pair["en"] for name, pair in CONTACT_SEO.items()})
                self.translate(self.website_view(website, "website.contactus"), CONTACT_SEO)

    def blog_title(self):
        """The heading of /blog, while it is still "Our Latest Posts"."""
        for website in self.env["website"].search([]):
            for key in BLOG_TITLE_VIEWS:
                view = self.website_view(website, key)
                if not view or "Our Latest Posts" not in (view.arch_db or ""):
                    continue
                root = etree.fromstring(view.arch_db)
                for node in root.iter("div"):
                    if (node.text or "").strip() == "Our Latest Posts":
                        node.tag = "h1"
                        node.text = BLOG_TITLE["en"]
                self.write_arch(view, etree.tostring(root, encoding="unicode"), {BLOG_TITLE["en"]: BLOG_TITLE["ar"]})

    def setup_website(self):
        """Contact data, only where the settings are still empty."""
        for name, value in PERSON.items():
            if self.website and not self.website[name]:
                pair = value if isinstance(value, dict) else None
                self.website[name] = pair["en"] if pair else value
                if pair:
                    self.translate(self.website, {name: pair})
        # /blog is a view of Odoo. Its search texts are filled when empty.
        view = self.env.ref("website_blog.blog_post_short", raise_if_not_found=False)
        if view and not view.website_meta_title and not view.website_meta_description:
            view.write({name: pair["en"] for name, pair in BLOG_INDEX.items()})
            self.translate(view, BLOG_INDEX)
        # The empty sample blog of Odoo would be one more page without content.
        sample = self.env.ref("website_blog.blog_blog_1", raise_if_not_found=False)
        if (sample and sample.active and sample.name == "Our blog"
                and not sample.with_context(active_test=False).blog_post_ids and any(self.files("posts"))):
            sample.active = False
            _logger.info("sameh_content: the empty sample blog was archived")
        if not self.arabic:
            _logger.warning("sameh_content: Arabic (%s) is not installed, only English was loaded", ARABIC)

    def common(self, data, texts):
        values = {name: pair["en"] for name, pair in texts.items() if pair}
        values["is_published"] = True
        return values

    def seo_texts(self, data):
        texts = {"website_meta_title": data.get("meta_title"), "website_meta_description": data.get("meta_description")}
        primary, secondary = data.get("primary_keyword"), data.get("secondary_keywords")
        if primary:
            secondary = secondary or {"en": [], "ar": []}
            texts["focus_keyword"] = primary
            texts["secondary_keywords"] = {lang: ", ".join(secondary[lang]) for lang in ("en", "ar")}
            texts["website_meta_keywords"] = {
                lang: ", ".join([primary[lang], *secondary[lang]]) for lang in ("en", "ar")}
        return texts

    def create_service(self, data):
        texts = {"name": data["name"], "h1": data["h1"], "summary": data["summary"],
                 "cta_text": data.get("cta"), **self.seo_texts(data)}
        record = self.env["sameh.service"].create({
            **self.common(data, texts), "slug": data["key"], "icon": data.get("icon"),
            "sequence": data.get("sequence") or 10, "search_intent": data.get("search_intent"),
        })
        self.translate(record, texts)
        return record

    def create_country(self, data):
        texts = {"name": data["name"], "h1": data["h1"], "summary": data["summary"],
                 "cta_text": data.get("cta"), **self.seo_texts(data)}
        country = self.env["res.country"].search([("code", "=", data["country_code"].upper())], limit=1)
        record = self.env["sameh.country.page"].create({
            **self.common(data, texts), "slug": data["key"], "country_id": country.id,
            "sequence": data.get("sequence") or 10, "search_intent": data.get("search_intent"),
        })
        self.translate(record, texts)
        return record

    def create_work(self, data):
        def pair(value):
            return value if isinstance(value, dict) else {"en": value, "ar": None} if value else None

        texts = {"name": data["name"], "h1": data["h1"], "summary": data["summary"],
                 "client_sector": pair(data.get("client_sector")), "country": pair(data.get("country")),
                 **self.seo_texts(data)}
        version = data.get("odoo_version")
        values = {
            **self.common(data, texts), "slug": data["key"], "url": data.get("url"),
            "odoo_version": version.get("en") if isinstance(version, dict) else version,
            "sequence": data.get("sequence") or 10,
        }
        image = self.work_image(data["key"])
        if image:
            values["image_1920"] = image
        record = self.env["sameh.case.study"].create(values)
        self.translate(record, texts)
        return record

    def work_image(self, key):
        try:
            path = file_path("sameh_theme/static/src/img/%s" % WORK_IMAGES[key])
        except (KeyError, FileNotFoundError, ValueError):
            return False
        return base64.b64encode(Path(path).read_bytes())

    def create_page(self, data):
        key = data["key"]
        texts = {"name": PAGE_NAMES.get(key) or data["h1"], "h1": data["h1"], "summary": data["summary"],
                 **self.seo_texts(data)}
        record = self.env["sameh.page"].create({**self.common(data, texts), "slug": key})
        self.translate(record, texts)
        return record

    def blog(self, key):
        topic = key.split("-")[0]
        topic = topic if topic in BLOGS else "erp"
        loaded, record = self.known("blog", topic)
        if record:
            return record
        if loaded:  # deleted by the owner
            return self.env["blog.blog"].search([], limit=1) or self.env["blog.blog"].create({"name": BLOGS[topic][0]["en"]})
        name, subtitle = BLOGS[topic]
        texts = {"name": name, "subtitle": subtitle, **BLOG_SEO[topic]}
        slug = name["en"].lower().replace(" ", "-")
        record = self.env["blog.blog"].create({field: pair["en"] for field, pair in texts.items()} | {"seo_name": slug})
        self.translate(record, texts)
        self.remember("blog", topic, record)
        return record

    def author(self):
        loaded, record = self.known("partner", "author")
        if record:
            return record
        name = PERSON["ss_person_name"]["en"]
        record = self.env["res.partner"].create({"name": name, "function": PERSON["ss_person_job"]["en"]})
        if not loaded:
            self.remember("partner", "author", record)
        # The articles store a copy of this name: read it from the database,
        # not from the empty value cached while the partner was created.
        self.env.flush_all()
        record.invalidate_recordset()
        return record

    def tag(self, pair):
        Tag = self.env["blog.tag"]
        tag = Tag.search([("name", "=ilike", pair["en"])], limit=1)
        if not tag:
            slug = re.sub(r"[^a-z0-9]+", "-", pair["en"].lower()).strip("-")
            tag = Tag.create({"name": pair["en"], "seo_name": slug or False})
            self.translate(tag, {"name": pair})
        return tag

    def create_post(self, data):
        texts = {"name": data["name"], "subtitle": data.get("subtitle"), "teaser_manual": data["teaser"],
                 **self.seo_texts(data)}
        tags = self.env["blog.tag"]
        for pair in data.get("tags") or []:
            tags |= self.tag(pair)
        record = self.env["blog.post"].create({
            **self.common(data, texts), "blog_id": self.blog(data["key"]).id, "author_id": self.author().id,
            "tag_ids": [(6, 0, tags.ids)], "search_intent": data.get("search_intent"), "content": "<p></p>",
            # Same Latin address in both languages.
            "seo_name": data["key"],
        })
        self.translate(record, texts)
        return record

    def link(self, kind, record, data, where):
        def find(target, name):
            result = []
            for key in data.get(name) or []:
                found = self.known(target, key)[1]
                if found:
                    result.append(found.id)
                else:
                    _logger.warning("sameh_content: %s: %s %r does not exist, skipped", where, name, key)
            return [(6, 0, result)]

        if kind == "service":
            record.related_service_ids = find("service", "related_services")
            # The link is stored once for both sides: add, never remove.
            record.case_study_ids = [(4, i) for i in find("work", "related_work")[0][2]]
        elif kind == "country":
            record.related_service_ids = find("service", "related_services")
            record.case_study_ids = find("work", "related_work")
            record.blog_post_ids = find("post", "related_posts")
        if kind in ("service", "country"):
            for position, faq in enumerate(data.get("faq") or [], 1):
                question = self.env["sameh.service.faq"].create({
                    "service_id" if kind == "service" else "country_page_id": record.id, "sequence": position, "name": faq["q"]["en"], "answer": "<p>-</p>"})
                self.translate(question, {"name": faq["q"]})
                self.write_html(question, "answer", [("", "<p>%s</p>" % faq["a"]["en"])],
                                [("", "<p>%s</p>" % faq["a"]["ar"])], "%s faq %d" % (where, position))
        if kind == "work":
            record.service_ids = [(4, i) for i in find("service", "related_services")[0][2]]
        elif kind == "post":
            record.related_service_ids = find("service", "related_services")
            record.related_post_ids = find("post", "related_posts")
            if data.get("pillar"):
                pillar = self.known("post", data["pillar"])[1]
                if pillar:
                    record.pillar_post_id = pillar
                else:
                    _logger.warning("sameh_content: %s: pillar %r does not exist", where, data["pillar"])


def uninstall_hook(env):
    env["ir.config_parameter"].sudo().search([("key", "=", LOADED)]).unlink()
