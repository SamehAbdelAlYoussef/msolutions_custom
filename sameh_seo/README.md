# sameh_seo

Service pages, case studies, topic clusters, structured data and lead source
for a bilingual Odoo 19 website. `sameh_content` holds the first texts.

Odoo keeps doing what it already does: menus, header and footer, blog,
scheduling, title and description, Open Graph and Twitter tags, canonical,
hreflang, sitemap, robots.txt, GA4 and Search Console keys.

## Pages

| Address | Record | Template |
| --- | --- | --- |
| `/services`, `/services/page/2` | `sameh.page` `services-index` + list | `sameh_seo.services_index` |
| `/services/<slug>` | `sameh.service` | `sameh_seo.service_page` |
| `/work`, `/work/page/2` | `sameh.page` `work-index` + list | `sameh_seo.work_index` |
| `/work/<slug>` | `sameh.case.study` | `sameh_seo.work_page` |
| `/countries`, `/countries/page/2` | `sameh.page` `countries-index` (optional) + list | `sameh_seo.countries_index` |
| `/countries/<slug>` | `sameh.country.page` | `sameh_seo.country_page` |
| `/about` | `sameh.page` `about` | `sameh_seo.about_page` |
| `/blog/go/<key>` | redirect (301) to the article with that SEO name, `support-guide` for example | |
| `/blog/...` | Odoo blog, with additions | `sameh_seo.blog_post_content`, `sameh_seo.blog_post_complete` |

Arabic pages have the same address after `/ar`. An unpublished or unknown
address is a real 404 for visitors. Website editors can open unpublished pages.
When the address of a published page changes, a 301 redirect is created.

Edit texts on the page itself, or in Website > Site > Content > Services,
Case Studies, Country Pages, Blog Posts, About and List Pages. The search title and
description are in Site > This page > Optimize SEO. "+ New" has Service and
Case Study.

## Structure and classes for the design

All classes start with `ss-`. Bootstrap classes sit beside them.

```
div#wrap.ss-page  + .ss-services-index | .ss-work-index | .ss-service | .ss-work | .ss-about
                    | .ss-countries-index | .ss-country
  header.ss-hero
    nav.ss-breadcrumb > ol.breadcrumb
    h1.ss-hero-title
    p.ss-hero-summary
    div.ss-hero-actions            (service) a.ss-btn-contact, a.ss-btn-whatsapp
    dl.ss-facts > div.ss-fact      (case study: sector, country, version, website)
  div.ss-cover > img               (case study)
  article.ss-section > div.ss-body (text of the editor)
     .ss-note   .ss-quote   pre.ss-code
  section.ss-section.ss-faq        h2.ss-section-title
     details.ss-faq-item > summary.ss-faq-question + div.ss-faq-answer
  section.ss-section.ss-section-list | -work | -articles | -services
     h2.ss-section-title
     div.ss-grid > .col > article.ss-card + .ss-service-card | .ss-work-card | .ss-post-card
        img.ss-card-img  p.ss-card-meta  h3.ss-card-title > a.ss-card-link  p.ss-card-text
     div.ss-pager
     .ss-country-card has img.ss-flag
  section.ss-section-countries     (service, case study) ul.ss-country-list > li.ss-country-item > a.ss-country-link > img.ss-flag
  section.ss-cta                   h2.ss-cta-title  p.ss-cta-text
     div.ss-cta-actions            a.ss-btn-contact  a.ss-btn-whatsapp
  section#ss-contact.ss-cta.ss-cta-form   (service) form in div.ss-form
```

Article, inside the Odoo template:

```
p.ss-post-meta > span.ss-reading-time, span.ss-reviewed
nav.ss-toc > h2.ss-toc-title + ol.ss-toc-list > li.ss-toc-item.ss-toc-level-2|3
div.ss-post-extra
  section.ss-section.ss-cluster > h2.ss-section-title, p.ss-cluster-pillar, ul.ss-cluster-list
  .ss-section-services  .ss-section-articles  .ss-cta
```

`data-ss-icon` on `.ss-service` and `.ss-service-card` carries the icon word.

## Leads

The form on a service page and the standard `/contactus` form create a CRM
lead. The lead stores *Service of Interest* and *Page of Origin*; both are
filters in CRM. Odoo 19 sends `/contactus` by email by default: at install the
untouched standard form is switched to a CRM lead. A customised form is left as is.

## Structured data

One script per page, built in `website._ss_jsonld`: `WebSite` and `Person`
(home, about), `Service`, `FAQPage` (only questions printed on the page),
`CreativeWork` (case study), `BlogPosting`, `BreadcrumbList`. There is no
`ProfessionalService`: it is a local business and needs a public address.
There are no ratings. A country page is a `Service` with
`areaServed`; no office in that country is claimed. `/countries` has no menu item:
it is linked from services, case studies and the sitemap.

## Settings before going live

1. Website > Configuration > Settings > Domain: `https://sameh.ink`. Canonical,
   hreflang and sitemap take their address from this field, so `http://` there
   puts `http://` everywhere. Also set the system parameter `web.base.url` to
   `https://sameh.ink`, and `web.base.url.freeze` to `True`, otherwise the next
   login of an administrator may change it.
2. The proxy must send `X-Forwarded-Proto` and Odoo must run with
   `proxy_mode = True`. Without it Odoo sees `http` and drops hreflang.
   Redirect http to https, and www to the main domain, in the proxy.
3. Settings > SEO: the GA4 key (`G-...`, Odoo also takes a `GTM-...` tag there), the
   Search Console code, Bing code, WhatsApp number, name, job and public profiles.
4. Settings > Privacy > Cookies Bar, if analytics is on.
5. Open `/sitemap.xml`. Odoo keeps it for 12 hours: after changing the domain,
   delete the attachments named `/sitemap-...` to rebuild it.
6. Search Console: add the property, verify, submit `https://sameh.ink/sitemap.xml`,
   then inspect the main pages in both languages. Bing can import from Search Console.

Events sent to Analytics: `whatsapp_click` and `generate_lead`, each with
`service` and `page_path`. Nothing is sent without a key, or before consent when the
cookies bar is on. Mark both as key events in GA4.

## Content files

`sameh_content` creates the records of its JSON files when installed. It never
changes a record that exists and never recreates a deleted one. The empty sample
blog "Our blog" is archived when articles are loaded. To load files
added later, run in the Odoo shell:

```python
from odoo.addons.sameh_content.hooks import load_content
load_content(env); env.cr.commit()
```

Every new version of `sameh_content` does the same during `-u`. Each run also fills
what is still empty or still Odoo's sample: images of services and articles
(`static/src/img/images.json`), author of the articles, `/contactus`,
`/contactus-thank-you` and the heading of `/blog`. An image the owner has set stays.

To change words in records that are already loaded, change the JSON file and add
the old and new words to `sameh_content/corrections.json`, then raise the version.
Words are replaced only where the old ones are still there exactly.
Give old words without links inside: links are stored with their final address.
A whole paragraph takes `"together": true` (both languages or none), a new first
paragraph `"insert_before_heading": true`, a wrong relation `"unlink"`, and an empty
old text fills a field without value. Each change is tried once in a database (system
parameter `sameh_content.corrected`), so nothing returns after the owner removed it.
`sameh_industry/corrections.json` does the same for the industries.

Check the files first: `python sameh_content/tools/validate.py`. It also refuses
years of experience in any text.

Images of services, projects, countries and articles have a translated description
(`image_alt`, `cover_alt`). The name is used when it is empty.

## Tests

`odoo-bin -d <database> -u sameh_seo,sameh_content --test-tags /sameh_seo,/sameh_content --stop-after-init`
