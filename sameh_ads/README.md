# Sameh Offers

Pictured offers inside the pages of the website. The page decides which offer fits.
The technical name is `sameh.ad`, but public addresses and class names (`/sd/...`, `sd-`) are neutral, because ad blockers hide anything called ad or banner.

## Use

Website > Offers. Write the offer, add a picture with its description, choose the pages, press **Preview**, then **Approve**. **Short Button** is the label for the narrow card (one or two words). Use a wide picture, about 2 to 1, with the subject in the middle and a dark background (#121110).
Only approved offers between their dates are shown, and only in languages in which the headline is written.
"Check before you approve" lists discounts, guarantees, numbers of years and other promises found in the text. It only reminds you.
The module installs five offers. They are plain records: change or delete them, an update does not bring them back.

| Shape | Where |
|---|---|
| Wide strip | Services, countries, projects and articles: after the text. Other pages: before the footer. One per page, never about the page itself. |
| Beside the text | Pages with a subject. From 1200 px: a card in the free space beside the text, or a narrow tab at the edge when there is no space. Below 1200 px: one tile in the text after the second section. |
| Corner card | From 992 px, only on pages without a side offer, once per visit, after the visitor has read a quarter of the page and stayed 8 seconds. |

The side offer hides while a strip, a tile, the open chat or its invitation is on the screen. Login, portal, contact and legal pages show no offers.

**How the side offer is chosen:** 1. offer about the service of the page (the service itself, the first related service of an article, or of its main guide),
2. pages you chose, 3. offer about another related service, 4. the offer without a service, as the general one. Priority decides between equals.
`/support` counts as the service `odoo-support`.

**Available now** appears only when the offer is set to say it and Settings > Website > Offers > Available Now is on. It is off at first.

**Building block:** drag "Offer from my services" (Content) into a page and optionally choose one offer. It replaces the automatic strip on that page.

## The right offer for the visitor

On pages without one subject (home, lists, search results) the browser chooses the offer by what the visitor looks for: services of the pages read (2 weeks) and the last search. The search is the one on this website, or `utm_term` / `utm_campaign` in the address of an advertisement. Fill "What Visitors Search For" on the offer, Arabic and English. Nothing about it is sent to the server. Offers for chosen places also answer a search.

"More Pictures" makes a set: the strip shows them one after the other and loads them only when it is in sight.

## Create with AI

"Create with AI" writes one offer, "All Services with AI" one for each service: text in both languages, search words and up to four pictures. The background job `Sameh Offers: write offers and draw pictures` does one step at a time, so the server needs cron workers. A problem (no picture key, quota used up) is written on the offer; "Continue with AI" goes on from there. Everything is a draft until it is approved.

## For other modules

`env['sameh.ad']._for_page(record=None)` returns the offer for a page as plain data, or `{}`:

    {id, headline, text, button, url, whatsapp_url, image_url, image_alt, available, service_slug, service_name}

- `record`: main record of the page (service, article, country page, industry, project, website page). Nothing: the general offer.
- Texts follow `env.lang`. Inside website routes the current website is used.
- `url` is a path without language prefix, a WhatsApp address, or a full address. `whatsapp_url` may be empty.
- Show "Available now" only when `available` is true.
- To count, send `o=<id>` by POST to `/sd/seen` and `/sd/go` from the browser (`navigator.sendBeacon`).
- `sameh_ai` must check `'sameh.ad' in env` first; neither module depends on the other.

## Counting and privacy

One line per offer and day: views (half visible for one second), clicks, requests. Employees, known robots and other sites are left out.
It is not protected against someone who sends false counts on purpose.
Nothing about the visitor is stored on the server. The browser keeps which offers were seen or closed (`sd_o`, `sd_c`): closed offers stay away for 30 days.
After a click a cookie holds the number of the offer for one day, so that a request can be linked to it. Odoo drops it when optional cookies are refused.
Mention both in the cookie policy.

Pages kept by Odoo's page store are up to an hour old. Approving or changing an offer empties that store, the browser checks the end date again, and counts do not depend on it.

## Tests

`odoo-bin -d <test database> -u sameh_ads --test-tags /sameh_ads --stop-after-init`
