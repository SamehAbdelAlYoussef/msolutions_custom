import re
from urllib.parse import quote

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.addons.website.tools import text_from_html
from odoo.exceptions import ValidationError
from odoo.http import request
from odoo.tools.json import scriptsafe

from .seo_mixins import is_safe_url


def _plain(html):
    return " ".join(text_from_html(str(html or ""), True).split())


class Website(models.Model):
    _inherit = "website"

    ss_whatsapp = fields.Char(
        "WhatsApp Number", help="International format, digits only, for example 201234567890.")
    ss_person_name = fields.Char("Person Name", translate=True, help="Who offers the services. Used in structured data.")
    ss_person_job = fields.Char("Job Title", translate=True)
    ss_person_links = fields.Text("Public Profiles", help="One address per line: LinkedIn, GitHub and so on.")
    ss_bing_verification = fields.Char(
        "Bing Verification Code", help="Only the code in content=\"...\" of the msvalidate.01 tag.")

    @api.constrains("ss_whatsapp", "ss_person_links", "ss_bing_verification")
    def _check_ss_settings(self):
        for website in self:
            if website.ss_whatsapp and not re.fullmatch(r"[1-9][0-9]{7,14}", website.ss_whatsapp):
                raise ValidationError(_("Write the WhatsApp number with the country code, digits only."))
            for link in (website.ss_person_links or "").split():
                if not is_safe_url(link):
                    raise ValidationError(_("This is not a full web address: %s", link))
            if website.ss_bing_verification and not re.fullmatch(r"[A-Za-z0-9]{8,64}", website.ss_bing_verification):
                raise ValidationError(_("The Bing code holds only letters and digits."))

    def _ss_whatsapp_url(self, topic=None):
        self.ensure_one()
        if not self.ss_whatsapp:
            return False
        text = _("Hello, I have a question about: %s", topic) if topic else _("Hello, I have a question about Odoo.")
        return "https://wa.me/%s?text=%s" % (self.ss_whatsapp, quote(text))

    def _ss_author_name(self, post):
        """Name of the author, in the language of the page for the owner."""
        self.ensure_one()
        website, name = self.sudo(), post.sudo().author_name
        if name and name == website.with_context(lang="en_US").ss_person_name:
            return website.ss_person_name
        return name

    def _ss_post_url(self, key):
        """Address of an article by its key (support-odoo-slow), for templates.
        Leads to the article list when the article is not published."""
        post = self.env["blog.post"]._ss_by_key(key)
        return post.website_url if post else "/blog"

    def _ss_consultation_url(self, service=None):
        """The consultation page of sameh_growth, or nothing without that module."""
        if not self.env.ref("sameh_growth.consultation", raise_if_not_found=False):
            return False
        return "/consultation" + ("?service=%s" % service.slug if service else "")

    def _ss_contact_url(self, service=None):
        """Contact page that remembers the service and the page of origin."""
        params = []
        if service:
            params.append("service=%s" % service.slug)
        if request:
            params.append("from=%s" % quote(request.httprequest.path))
        return "/contactus" + ("?" + "&".join(params) if params else "")

    def _get_canonical_url(self):
        # Set by the blog controller when an article names another original.
        # hreflang disappears with it: website._is_canonical_url turns False.
        override = request and getattr(request, "ss_canonical_url", None)
        return override or super()._get_canonical_url()

    def _search_get_details(self, search_type, order, options):
        result = super()._search_get_details(search_type, order, options)
        for name, model in (("ss_services", "sameh.service"), ("ss_work", "sameh.case.study"),
                            ("ss_countries", "sameh.country.page")):
            if search_type in (name, "all"):
                result.append(self.env[model]._search_get_detail(self, order, options))
        return result

    def get_suggested_controllers(self):
        url_for = self.env["ir.http"]._url_for
        return super().get_suggested_controllers() + [
            (_("Services"), url_for("/services"), "sameh_seo"),
            (_("Work"), url_for("/work"), "sameh_seo"),
            (_("Countries"), url_for("/countries"), "sameh_seo"),
            (_("About"), url_for("/about"), "sameh_seo"),
        ]

    # ------------------------------------------------------------------
    # Structured data
    # ------------------------------------------------------------------

    def _ss_absolute(self, path):
        """Complete address of ``path`` in the language of the page."""
        return self.get_base_url().rstrip("/") + self.env["ir.http"]._url_for(path or "/")

    def _ss_image(self, record, field="image_1024"):
        return self.get_base_url().rstrip("/") + self.image_url(record, field)

    def _ss_ld_owner(self, full=False):
        """The person who does the work, or the company when no person is set.

        No LocalBusiness or ProfessionalService: they need a public address.
        """
        root = self.get_base_url().rstrip("/")
        if not self.ss_person_name:
            return {"@type": "Organization", "@id": root + "/#organization",
                    "name": self.company_id.sudo().name, "url": root + "/"}
        node = {"@type": "Person", "@id": root + "/#person", "name": self.ss_person_name, "url": root + "/"}
        if full:
            if self.ss_person_job:
                node["jobTitle"] = self.ss_person_job
            links = (self.ss_person_links or "").split()
            if links:
                node["sameAs"] = links
            services = self.env["sameh.service"].sudo().search(
                [("is_published", "=", True)] + self.website_domain())
            if services:
                node["knowsAbout"] = services.mapped("name")
        return node

    def _ss_ld_website(self):
        root = self.get_base_url().rstrip("/")
        return {
            "@type": "WebSite", "@id": root + "/#website", "url": root + "/", "name": self.name,
            "inLanguage": [lang.code.replace("_", "-") for lang in self.language_ids],
            "publisher": {"@id": self._ss_ld_owner()["@id"]},
        }

    def _ss_ld_breadcrumbs(self, crumbs):
        return {
            "@type": "BreadcrumbList", "@id": self._ss_absolute(crumbs[-1][1]) + "#breadcrumb",
            "itemListElement": [
                {"@type": "ListItem", "position": position, "name": name, "item": self._ss_absolute(url)}
                for position, (name, url) in enumerate(crumbs, 1)
            ],
        }

    def _ss_ld_service(self, service):
        url = self._ss_absolute(service.website_url)
        node = {
            "@type": "Service", "@id": url + "#service", "url": url, "name": service.name,
            "description": service.website_meta_description or service.summary or service.name,
            "provider": {"@id": self._ss_ld_owner()["@id"]},
        }
        if service._name == "sameh.country.page":
            # The area served only: no office in the country is claimed.
            node["areaServed"] = {"@type": "Country", "name": service.country_id.name,
                                  "identifier": service.country_id.code}
        if service.image_1920:
            node["image"] = self._ss_image(service)
        nodes = [node]
        # The same questions are printed on the page by the same template.
        faqs = [(faq.name, _plain(faq.answer)) for faq in service.faq_ids]
        faqs = [(question, answer) for question, answer in faqs if answer]
        if faqs:
            nodes.append({
                "@type": "FAQPage", "@id": url + "#faq", "about": {"@id": node["@id"]},
                "mainEntity": [
                    {"@type": "Question", "name": question,
                     "acceptedAnswer": {"@type": "Answer", "text": answer}}
                    for question, answer in faqs
                ],
            })
        return nodes

    def _ss_ld_post(self, post):
        url = self._ss_absolute(post.website_url)
        owner = self._ss_ld_owner()
        author_name = self._ss_author_name(post)
        is_owner = owner["@type"] == "Person" and author_name == self.ss_person_name
        node = {
            "@type": "BlogPosting", "@id": url + "#article", "url": url, "mainEntityOfPage": url,
            "headline": post.name,
            "description": post.website_meta_description or post.subtitle or post.teaser,
            "datePublished": fields.Datetime.to_string(post.post_date).replace(" ", "T") + "Z",
            "dateModified": fields.Datetime.to_string(max(post.write_date, post.post_date)).replace(" ", "T") + "Z",
            "inLanguage": (self.env.lang or "en_US").replace("_", "-"),
            "author": {"@id": owner["@id"]} if is_owner or not author_name else {"@type": "Person", "name": author_name},
            "publisher": {"@id": owner["@id"]},
        }
        link = post._ss_cover_url()
        if link:
            node["image"] = link if link.startswith("http") else self.get_base_url().rstrip("/") + link
        if post.pillar_post_id:
            pillar = post.pillar_post_id._ss_filter_visible()
            if pillar:
                node["isPartOf"] = {"@type": "BlogPosting", "@id": self._ss_absolute(pillar.website_url) + "#article",
                                    "name": pillar.name, "url": self._ss_absolute(pillar.website_url)}
        return node

    def _ss_ld_work(self, work):
        url = self._ss_absolute(work.website_url)
        node = {
            "@type": "CreativeWork", "@id": url + "#work", "url": url, "name": work.name,
            "description": work.website_meta_description or work.summary or work.name,
            "creator": {"@id": self._ss_ld_owner()["@id"]},
        }
        if work.image_1920:
            node["image"] = self._ss_image(work)
        return node

    def _ss_ld_page(self, record, nodes):
        """The page itself: it ties the main thing, the breadcrumbs and the site together."""
        if not request:
            return []
        url = self._get_canonical_url()
        node = {
            "@type": "ProfilePage" if record and record._name == "sameh.page" and record.slug == "about" else "WebPage",
            "@id": url + "#webpage", "url": url, "inLanguage": (self.env.lang or "en_US").replace("_", "-"),
            "isPartOf": {"@id": self.get_base_url().rstrip("/") + "/#website"},
        }
        if record and "write_date" in record:
            node["dateModified"] = fields.Datetime.to_string(record.write_date).replace(" ", "T") + "Z"
        main = next((n for n in nodes if n["@type"] in ("Service", "CreativeWork", "BlogPosting")), None)
        if main:
            node["mainEntity"] = {"@id": main["@id"]}
        elif node["@type"] == "ProfilePage":
            node["mainEntity"] = {"@id": self._ss_ld_owner()["@id"]}
        crumbs = next((n for n in nodes if n["@type"] == "BreadcrumbList"), None)
        if crumbs:
            node["breadcrumb"] = {"@id": crumbs["@id"]}
        return [node]

    def _ss_jsonld(self, main_object=None, breadcrumbs=None):
        """JSON-LD of the current page, safe to print inside a script tag."""
        self.ensure_one()
        nodes = []
        model = getattr(main_object, "_name", None)
        record = main_object.sudo() if model and len(main_object) == 1 else None
        path = self.env["ir.http"]._url_for("/") if request else "/"
        is_home = bool(request) and request.httprequest.path.rstrip("/") in ("", path.rstrip("/"))
        if record and model in ("sameh.service", "sameh.country.page"):
            nodes += self._ss_ld_service(record)
        elif record and model == "sameh.case.study":
            nodes.append(self._ss_ld_work(record))
        elif record and model == "blog.post":
            nodes.append(self._ss_ld_post(record))
            breadcrumbs = [(_("Blog"), "/blog"),
                           (record.blog_id.name, "/blog/%s" % self.env["ir.http"]._slug(record.blog_id)),
                           (record.name, record.website_url)]
        if breadcrumbs:
            nodes.append(self._ss_ld_breadcrumbs(breadcrumbs))
        is_page = model == "website.page" and record and record.url in ("/contactus", "/support")
        if not (nodes or is_home or is_page):
            return ""
        nodes = self._ss_ld_page(record, nodes) + nodes + [self._ss_ld_website(), self._ss_ld_owner(full=True)]
        # scriptsafe escapes <, > and &, so no text can close the script tag.
        return Markup(scriptsafe.dumps({"@context": "https://schema.org", "@graph": nodes}, ensure_ascii=False))
