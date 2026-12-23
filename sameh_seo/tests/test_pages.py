import re
from datetime import timedelta

from odoo import fields, http
from odoo.tests import tagged

from .common import SamehCase, structured_data


@tagged("post_install", "-at_install")
class TestPages(SamehCase):

    def get(self, url, status=200):
        # Odoo sends a returning visitor to the language of the last visit.
        self.opener.cookies.pop("frontend_lang", None)
        response = self.url_open(url, allow_redirects=False)
        self.assertEqual(response.status_code, status, url)
        return response.text

    def test_routes_both_languages(self):
        for url in ("/services", "/services/test-repair", "/work", "/work/test-project", "/countries", "/countries/test-iraq"):
            for prefix in ("", self.ar):
                html = self.get(prefix + url)
                self.assertEqual(len(re.findall(r"<h1[\s>]", html)), 1, prefix + url)
                self.assertEqual(html.count('rel="canonical"'), 1)
                self.assertEqual(html.count('property="og:title"'), 1)
                self.assertIn("BreadcrumbList", structured_data(html))

    def test_head_texts(self):
        html = self.get("/services/test-repair")
        self.assertIn("<title>Repair title</title>", html)
        self.assertIn('<meta name="description" content="Repair description"', html)

    def test_arabic_links_keep_the_language(self):
        html = self.get(self.ar + "/services/test-repair")
        self.assertIn("إصلاح الاختبارات", html)
        # Written in the page text as /services/test-hidden.
        self.assertIn('href="%s/services/test-hidden"' % self.ar, html)

    def test_not_found(self):
        self.get("/services/does-not-exist", 404)
        self.get("/work/does-not-exist", 404)
        self.get("/services/page/99", 404)
        self.get("/work/page/99", 404)

    def test_unpublished_is_hidden_from_visitors(self):
        self.get("/services/test-hidden", 404)
        self.assertNotIn("Hidden Service", self.get("/services"))
        self.assertNotIn("Hidden Service", self.get("/work/test-project"))
        self.assertNotIn("test-hidden", self.get("/sitemap.xml"))

    def test_sitemap(self):
        html = self.get("/sitemap.xml")
        for url in ("/services", "/work", "/services/test-repair", "/work/test-project"):
            self.assertIn(url + "</loc>", html)

    def test_structured_data(self):
        html = self.get("/services/test-repair")
        nodes = structured_data(html)
        self.assertEqual(nodes["Service"]["name"], "Test Repair")
        self.assertEqual(nodes["Person"]["name"], "Test Person")
        self.assertEqual(nodes["Service"]["provider"]["@id"], nodes["Person"]["@id"])
        self.assertEqual(nodes["WebPage"]["mainEntity"]["@id"], nodes["Service"]["@id"])
        self.assertEqual(nodes["WebPage"]["isPartOf"]["@id"], nodes["WebSite"]["@id"])
        # The text keeps its meaning, and cannot close the script tag.
        self.assertEqual(nodes["FAQPage"]["mainEntity"][0]["name"], "Is </script><b>it</b> safe?")
        self.assertNotIn("</script><b>it</b>", html)
        self.assertEqual(nodes["BreadcrumbList"]["itemListElement"][-1]["name"], "Test Repair")
        self.assertNotIn("FAQPage", structured_data(self.get("/work/test-project")))

    def test_country_page(self):
        html = self.get("/countries/test-iraq")
        self.assertIn("/country_flags/iq.png", html)
        self.assertIn("/services/test-repair", html)
        self.assertNotIn("Hidden Service", html)
        nodes = structured_data(html)
        self.assertEqual(nodes["Service"]["areaServed"]["identifier"], "IQ")
        self.assertNotIn("address", nodes["Service"])
        self.assertIn("FAQPage", nodes)
        self.assertIn("/countries/test-iraq", self.get("/services/test-repair"))
        self.assertIn("/countries/test-iraq</loc>", self.get("/sitemap.xml"))
        self.country.is_published = False
        self.get("/countries/test-iraq", 404)
        self.assertNotIn("/countries/test-iraq", self.get("/services/test-repair"))

    def test_renamed_address_redirects(self):
        self.service.slug = "test-repair-new"
        response = self.url_open("/services/test-repair", allow_redirects=False)
        self.assertEqual(response.status_code, 301)
        self.assertTrue(response.headers["Location"].endswith("/services/test-repair-new"))
        response = self.url_open(self.ar + "/services/test-repair", allow_redirects=False)
        self.assertEqual(response.status_code, 301)
        self.assertTrue(response.headers["Location"].endswith(self.ar + "/services/test-repair-new"))
        self.get("/services/test-repair-new")

    def _post(self, **values):
        blog = self.env["blog.blog"].create({"name": "Test Blog"})
        return self.env["blog.post"].create({
            "name": "Test Article", "blog_id": blog.id, "is_published": True,
            "content": "<h2>One</h2><p>a</p><h2>Two</h2><p>b</p><h3>Three</h3>",
            "related_service_ids": [(6, 0, (self.service + self.hidden).ids)], **values})

    def test_article(self):
        post = self._post()
        html = self.get(post.website_url)
        self.assertIn('href="#two"', html)
        self.assertIn('id="two"', html)
        self.assertIn("/services/test-repair", html)
        self.assertNotIn("Hidden Service", html)
        nodes = structured_data(html)
        self.assertEqual(nodes["BlogPosting"]["headline"], "Test Article")
        self.assertIn(post.website_url, self.get("/sitemap.xml"))
        self.assertIn('href="%s/services/test-repair"' % self.ar, self.get(self.ar + post.website_url))

    def test_short_article_address(self):
        post = self._post(seo_name="test-key")
        for prefix in ("", self.ar):
            self.opener.cookies.pop("frontend_lang", None)
            response = self.url_open(prefix + "/blog/go/test-key", allow_redirects=False)
            self.assertEqual(response.status_code, 301)
            self.assertTrue(response.headers["Location"].endswith(prefix + post.website_url))
        self.get("/blog/go/missing", 404)

    def test_canonical_override(self):
        post = self._post(canonical_url="https://example.com/original")
        html = self.get(post.website_url)
        self.assertIn('<link rel="canonical" href="https://example.com/original"', html)
        self.assertNotIn("hreflang=", html[:html.index("</head>")])

    def test_scheduled_article_is_not_linked(self):
        post = self._post()
        later = self._post(name="Future Article", post_date=fields.Datetime.now() + timedelta(days=5))
        post.related_post_ids = later
        self.assertNotIn("Future Article", self.get(post.website_url))
        self.assertNotIn("Future Article", self.get("/services/test-repair"))

    def test_lead_remembers_service_and_page(self):
        def send(referrer, **extra):
            self.authenticate(None, None)
            before = self.env["crm.lead"].search([], order="id desc", limit=1).id
            response = self.url_open("/website/form/crm.lead", data={
                "name": "Question", "contact_name": "Visitor", "email_from": "visitor@example.com",
                "description": "Hello", "csrf_token": http.Request.csrf_token(self), **extra,
            }, headers={"Referer": self.base_url() + referrer})
            self.assertIn("id", response.json(), response.text)
            return self.env["crm.lead"].search([("id", ">", before or 0)], limit=1)

        lead = send("/services/test-repair")
        self.assertEqual(lead.ss_service_id, self.service)
        self.assertEqual(lead.ss_source_url, "/services/test-repair")
        lead = send("/contactus?service=test-repair&from=/blog/x")
        self.assertEqual(lead.ss_service_id, self.service)
        self.assertEqual(lead.ss_source_url, "/blog/x")
        lead = send("/contactus?service=nope&from=//evil.example")
        self.assertFalse(lead.ss_service_id)
        self.assertEqual(lead.ss_source_url, "/contactus")
        lead = send("/contactus", ss_service_id=str(self.service.id), ss_source_url="/services/test-repair")
        self.assertEqual(lead.ss_service_id, self.service)

    def test_contact_page_creates_a_lead(self):
        self.assertIn('data-model_name="crm.lead"', self.get("/contactus"))

    def test_page_data_and_links(self):
        self.assertEqual(structured_data(self.get("/contactus"))["WebPage"]["@id"].rsplit("/", 1)[-1], "contactus#webpage")
        for url in ("/services/test-repair", "/countries/test-iraq"):
            self.assertIn('href="/countries"', self.get(url))
        # The consultation page belongs to sameh_growth: no link without it.
        known = self.env.ref("sameh_growth.consultation", raise_if_not_found=False)
        self.assertEqual("/consultation?service=test-repair" in self.get("/services/test-repair"), bool(known))
