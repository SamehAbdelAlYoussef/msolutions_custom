import math
import re
import unicodedata
from collections import Counter

from lxml import etree, html as lxml_html

from odoo import api, fields, models
from odoo.fields import Domain

CHUNK_SIZE = 1200
BLOCK_TAGS = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "td", "th", "tr", "br", "blockquote", "pre", "dt", "dd"}
ARABIC_LETTERS = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "ـ": None,
})
STOP_WORDS = set("""
a an and are as at be by can do does for from have how i in is it me my of on or our the this to we what when where which who
why will with you your about
في من على الى عن هل ما ماذا كيف متى اين هذا هذه ذلك التي الذي مع او ان لا لم هو هي انا نحن كل عند لدي لديكم اريد
""".split())
CONTENT_MODELS = ("sameh.service", "sameh.case.study", "sameh.country.page", "sameh.industry", "sameh.page", "sameh.credential", "blog.post", "website.page")


def tokens(text):
    """Comparable words of an English or Arabic text (light stemming)."""
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = "".join(c for c in text if not unicodedata.combining(c)).translate(ARABIC_LETTERS)
    result = []
    for word in re.findall(r"[^\W_]+", text):
        if word in STOP_WORDS or (len(word) == 1 and not word.isdigit()):
            continue
        if "\u0600" <= word[0] <= "\u06ff":
            for prefix in ("وال", "بال", "كال", "فال", "لل", "ال"):
                if word.startswith(prefix) and len(word) - len(prefix) >= 3:
                    word = word[len(prefix):]
                    break
            for suffix in ("ات", "ون", "ين", "ها", "ه"):
                if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                    word = word[:-len(suffix)]
                    break
        elif len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        result.append(word[:60])
    return result


def html_lines(content):
    """Plain text of an HTML fragment, one line per block."""
    if not content or not str(content).strip():
        return []
    root = lxml_html.fragment_fromstring(str(content), create_parent="div")
    for element in root.xpath("//script|//style|//svg|//form|//template|//comment()"):
        element.drop_tree()
    for element in root.iter():
        if element.tag in BLOCK_TAGS:
            element.text = "\n" + (element.text or "")
            element.tail = "\n" + (element.tail or "")
    lines = (" ".join(line.split()) for line in "".join(root.itertext()).split("\n"))
    return [line for line in lines if line]


def split_chunks(lines):
    chunks, current = [], ""
    for line in lines:
        while len(line) > CHUNK_SIZE:
            cut = line.rfind(" ", 0, CHUNK_SIZE)
            cut = cut if cut > 0 else CHUNK_SIZE
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:cut])
            line = line[cut:].strip()
        if current and len(current) + len(line) > CHUNK_SIZE:
            chunks.append(current)
            current = ""
        current = "%s\n%s" % (current, line) if current else line
    return chunks + [current] if current else chunks


class SamehAiChunk(models.Model):
    """Public copy of the published pages. Holds nothing a visitor cannot read."""
    _name = "sameh.ai.chunk"
    _description = "Published Text"
    _order = "website_id, res_model, res_id, lang, sequence"
    _rec_name = "title"

    website_id = fields.Many2one("website", required=True, index=True, ondelete="cascade", readonly=True)
    lang = fields.Char("Language", required=True, readonly=True)
    res_model = fields.Char("Model", required=True, readonly=True)
    res_id = fields.Integer("Record", required=True, readonly=True)
    sequence = fields.Integer(readonly=True)
    title = fields.Char(required=True, readonly=True)
    url = fields.Char("Address", required=True, readonly=True)
    content = fields.Text(required=True, readonly=True)
    tokens = fields.Text(readonly=True)

    _record_idx = models.Index("(res_model, res_id)")
    _tokens_idx = models.Index("USING GIN (to_tsvector('simple', tokens))")

    # ------------------------------------------------------------------
    # What is public
    # ------------------------------------------------------------------

    @api.model
    def _public_env(self, website, lang):
        """Environment of an anonymous visitor: record rules decide what is seen."""
        return self.env(user=website.user_id.id, su=False, context={
            "website_id": website.id, "lang": lang, "active_test": True,
        })

    @api.model
    def _visible(self, website, lang, model, ids=None):
        env = self._public_env(website, lang)
        if model not in env:  # sameh.industry and sameh.credential come from modules that may be missing
            return env["sameh.service"]
        domain = Domain("id", "in", ids) if ids is not None else Domain.TRUE
        if model == "blog.post":
            return env[model]._ss_visible(domain)
        domain &= Domain("is_published", "=", True)
        if "website_id" in env[model]._fields:
            domain &= Domain(env["website"].browse(website.id).website_domain())
        if model != "website.page":
            return env[model].search(domain)
        pages = env[model].sudo().search(domain & Domain("website_indexed", "=", True), order="website_id, id")
        now = fields.Datetime.now()
        # A page of this website replaces the generic page of the same address.
        by_url = {}
        for page in pages:
            by_url.setdefault(page.url, page)
        return env[model].sudo().union(*[
            page for page in by_url.values()
            if not page.view_id.visibility and not page.view_id.group_ids and page.view_id.active
            and (not page.date_publish or page.date_publish <= now)
        ])

    @api.model
    def _page_html(self, page):
        """Static text of a page. Parts with a condition or a group are left out."""
        tree = page.view_id._get_combined_arch()
        wrap = tree.xpath("//*[@id='wrap']")
        if not wrap:
            return ""
        for element in wrap[0].xpath(".//*[@groups or @t-if or @t-elif or @t-else or @t-foreach or @t-call or @t-out or @t-esc or @t-field]"):
            self._drop(element)
        return etree.tostring(wrap[0], encoding="unicode", method="html", with_tail=False)

    @api.model
    def _drop(self, element):
        parent = element.getparent()
        if parent is None:
            return
        if element.tail:
            previous = element.getprevious()
            if previous is not None:
                previous.tail = (previous.tail or "") + element.tail
            else:
                parent.text = (parent.text or "") + element.tail
        parent.remove(element)

    @api.model
    def _record_html(self, record):
        """(title, introduction, html) of one visible record in its language."""
        if record._name == "website.page":
            return record.name, "", self._page_html(record)
        if record._name == "blog.post":
            return record.name, record.subtitle or "", record.content or ""
        if record._name == "sameh.credential":
            facts = [
                record.env._("Certificate of completion of a course, issued by %s.", record.issuer),
                record._date_label() and record.env._("Issued: %s.", record._date_label()), record.covers,
                record.verify_url and record.env._("Anyone can verify it with the link on this website.")]
            return record.name, " ".join(filter(None, facts)), ""
        body = "".join(record[name] or "" for name in ("body", "problems", "coverage") if name in record._fields)
        if "faq_ids" in record._fields:
            for faq in record.sudo().faq_ids:
                body += "<h3>%s</h3>%s" % (lxml_html.tostring(self._text_node(faq.name), encoding="unicode"), faq.answer or "")
        return record.h1 or record.name, record.summary or "", body

    @api.model
    def _text_node(self, text):
        node = lxml_html.Element("span")
        node.text = text or ""
        return node

    @api.model
    def _localized_url(self, website, lang, url):
        if lang == website.default_lang_id.code:
            return url
        code = self.env["res.lang"].sudo()._get_data(code=lang).url_code
        return "/%s%s" % (code, "" if url == "/" else url)

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    @api.model
    def _build(self, website):
        result = []
        default = website.default_lang_id.code
        langs = [default] + [lang.code for lang in website.language_ids if lang.code != default]
        for model in CONTENT_MODELS:
            originals = {}
            for lang in langs:
                for record in self._visible(website, lang, model):
                    title, intro, body = self._record_html(record)
                    lines = [line for line in [" ".join(intro.split()), *html_lines(body)] if line]
                    if lang == default:
                        originals[record.id] = lines
                    elif lines == originals.get(record.id):
                        continue  # not translated yet
                    url = record.url if model == "website.page" else "/about#certificates" if model == "sameh.credential" else record.website_url
                    if not url or not url.startswith("/") or url.startswith("//"):
                        continue
                    for sequence, content in enumerate(split_chunks(lines)):
                        result.append({
                            "website_id": website.id, "lang": lang, "res_model": model, "res_id": record.id,
                            "sequence": sequence, "title": title, "url": self._localized_url(website, lang, url),
                            "content": content, "tokens": " ".join(tokens("%s %s" % (title, content))),
                        })
        return result

    @api.model
    def _refresh(self):
        Chunk = self.sudo()
        for website in self.env["website"].sudo().search([]):
            wanted = {tuple(vals.values()): vals for vals in self._build(website)}
            stale = Chunk.browse()
            for chunk in Chunk.search([("website_id", "=", website.id)]):
                key = (chunk.website_id.id, chunk.lang, chunk.res_model, chunk.res_id, chunk.sequence,
                       chunk.title, chunk.url, chunk.content, chunk.tokens)
                if wanted.pop(key, None) is None:
                    stale |= chunk
            stale.unlink()
            Chunk.create(list(wanted.values()))

    def action_refresh(self):
        self.env["website"].check_access("write")
        self._refresh()
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    @api.model
    def _forget(self, model, ids):
        """Changed records leave the copy at once and come back with the next
        refresh, so an unpublished or corrected text is never quoted."""
        if ids:
            self.sudo().search([("res_model", "=", model), ("res_id", "in", list(ids))]).unlink()
        self._schedule()

    @api.model
    def _schedule(self):
        data = self.env.cr.precommit.data
        cron = self.env.ref("sameh_ai.ir_cron_refresh", raise_if_not_found=False)
        if cron and not data.get("sameh_ai_refresh"):
            data["sameh_ai_refresh"] = True
            cron.sudo()._trigger()

    @api.model
    def _of_model(self, website, lang, model, limit):
        """First text of each published record, in the language of the visitor."""
        found = self.browse()
        for record in self._visible(website, lang, model)[:limit]:
            chunks = self.sudo().search([("website_id", "=", website.id), ("res_model", "=", model), ("res_id", "=", record.id), ("sequence", "=", 0)])
            found |= (chunks.filtered(lambda chunk: chunk.lang == lang) or chunks)[:1]
        return found

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    @api.model
    def _search_text(self, website, lang, question, limit=6):
        """Best matching chunks, in the language of the visitor first."""
        words = list(dict.fromkeys(tokens(question)))[:40]
        if not words:
            return self.browse()
        query = " | ".join("'%s'" % word for word in words)
        self.flush_model()
        self.env.cr.execute("""
            SELECT id, lang, tokens, title FROM sameh_ai_chunk
             WHERE website_id = %s AND to_tsvector('simple', tokens) @@ to_tsquery('simple', %s)
        """, [website.id, query])
        rows = [(cid, code, Counter(text.split()), set(tokens(title))) for cid, code, text, title in self.env.cr.fetchall()]
        found = self.browse()
        total = self.sudo().search_count([("website_id", "=", website.id)])
        frequency = Counter(word for _id, _lang, counts, _title in rows for word in words if word in counts)
        scored = []
        for cid, code, counts, title in rows:
            score = sum(
                math.log(1 + total / frequency[word]) * (counts[word] / (counts[word] + 1.2) + (word in title))
                for word in words if word in counts)
            scored.append((code == lang, score, cid))
        per_page = Counter()
        for _same, _score, cid in sorted(scored, key=lambda row: (-row[0], -row[1], row[2])):
            chunk = self.sudo().browse(cid)
            page = (chunk.res_model, chunk.res_id)
            if per_page[page] >= 2 or not self._visible(website, lang, chunk.res_model, [chunk.res_id]):
                continue
            per_page[page] += 1
            found |= chunk
            if len(found) == limit:
                break
        return found


class SamehAiIndexed(models.AbstractModel):
    _name = "sameh.ai.indexed"
    _description = "Content the assistant can read once published"

    def _sa_forget(self):
        self.env["sameh.ai.chunk"]._forget(self._name, self.ids)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sa_forget()
        return records

    def write(self, vals):
        result = super().write(vals)
        self._sa_forget()
        return result

    def unlink(self):
        self._sa_forget()
        return super().unlink()

    def _update_field_translations(self, *args, **kwargs):
        result = super()._update_field_translations(*args, **kwargs)
        self._sa_forget()
        return result


class SamehServiceFaq(models.Model):
    _name = "sameh.service.faq"
    _inherit = ["sameh.service.faq", "sameh.ai.indexed"]

    def _sa_forget(self):
        self.service_id._sa_forget()
        self.country_page_id._sa_forget()
        if "industry_id" in self._fields and self.industry_id:
            self.env["sameh.ai.chunk"]._forget("sameh.industry", self.industry_id.ids)


class SamehCaseStudy(models.Model):
    _name = "sameh.case.study"
    _inherit = ["sameh.case.study", "sameh.ai.indexed"]


class SamehCountryPage(models.Model):
    _name = "sameh.country.page"
    _inherit = ["sameh.country.page", "sameh.ai.indexed"]


class SamehPage(models.Model):
    _name = "sameh.page"
    _inherit = ["sameh.page", "sameh.ai.indexed"]


class WebsitePage(models.Model):
    _name = "website.page"
    _inherit = ["website.page", "sameh.ai.indexed"]


class IrUiView(models.Model):
    _inherit = "ir.ui.view"

    def _sa_forget_pages(self):
        if self.env.context.get("install_mode") or not self.env.registry.ready:
            return
        views = self.sudo()
        while views.inherit_id - views:
            views |= views.inherit_id
        pages = self.env["website.page"].sudo().search([("view_id", "in", views.ids)])
        if pages:
            pages._sa_forget()

    def write(self, vals):
        result = super().write(vals)
        if vals.keys() & {"arch", "arch_db", "arch_base", "active", "visibility", "group_ids"}:
            self._sa_forget_pages()
        return result

    def _update_field_translations(self, *args, **kwargs):
        result = super()._update_field_translations(*args, **kwargs)
        self._sa_forget_pages()
        return result
