# Sameh Visitors

Who comes to the website, on which page and service each visitor stopped, and the follow-up until the lead is won or lost.
Built on Odoo's own `website.visitor`, `website.track` and CRM leads. Depends on `website_crm`, `sameh_seo` and `sameh_growth`.
Uses `sameh_ai`, `sameh_support`, `sameh_industry`, `sameh_work` and `sameh_ads` when they are installed.

## Install

    odoo-bin -d <database> -i sameh_visitors --stop-after-init

Menu **Visitors** (sales role): Overview, Visitors, Follow-up, Reports, Configuration.
Settings: Website > Configuration > Settings > Visitors.

## What is recorded

The browser sends one small report when a page opens and one when it is left (`/sv/p`, no page waits for it). This also works
for cached pages and for our own controllers, which Odoo skips. Odoo's recording on the server is off while Record Visits is on,
so a page is never counted twice and a page view costs no query.

| Who | What is kept |
|---|---|
| Everybody except robots and you | Daily totals: page, country, language, device, source |
| Visitors who may be remembered | One visitor with a timeline: pages, time, how far the page was read, actions, first page, source, city |
| People who gave details (form, ticket, chat form, number, sign-in) | The same, with the name and the lead. Earlier visits of that browser are joined |

- Actions: WhatsApp, phone and email clicks, form started and sent, assistant asked, ticket, offer clicked, number left.
- Odoo's cookies bar decides who may be remembered. **Bar off: everybody. Bar on: only after "yes" to optional cookies.** Turn it on
  in the website settings if you want to ask first. The cookie `sv_v` keeps the same visitor between visits.
- The IP address is not stored. The country and city come from the GeoIP database of the server.
- Nobody is identified without giving details: no fingerprint, no look-up, no guess.
- A browser that opens the website while signed in as an employee is left out for a year. Use **This Is Me** for another device.
- Query strings, the back office, the customer portal and addresses that do not exist are never recorded.
- Anonymous visitors are deleted after 180 days without a visit (setting; Odoo's own daily job does it). Totals stay for 25 months.

## Interest

0 to 100. Hot from 50, Warm from 25. The visitor page shows each reason with its points.

| Reason | Points |
|---|---|
| Service read (up to three), the main one more than once | 10 each, +15 |
| Contact or support page | 10 |
| Form or chat form sent, number left | 40 |
| WhatsApp click, ticket | 30 |
| Phone or email click | 20 |
| Form started, assistant asked | 15 |
| Offer clicked | 10 |
| Came back | 10 a visit, at most 20 |
| Three minutes or more on the website | 10 |

These numbers are a starting point, not a measured model (`models/website_visitor.py`).

## Follow-up

The columns New, Interested, Contacted, Quoted, Won and Lost show the CRM lead. Moving a card moves the lead. The CRM stage says
which column it belongs to (field Visitor Follow-up): New = Interested, Qualified = Contacted, Proposition = Quoted. A lead that
is won must first go back to another column before it can be lost (rule of Odoo).

**WhatsApp button**: only for a number whose owner ticked the box. It opens a message in the language of the person that you can
change, then opens WhatsApp. **You press Send there.** The text is noted on the lead and the next step is planned. Odoo cannot see
if you really sent it. Texts: Configuration > WhatsApp Messages, by stage and service, in both languages.

**The box**: never ticked in advance. Date, text, page and number are saved on the lead. After a change of the number it no longer
counts. It is on the invitation, the service form and `/consultation`. For `/contactus` add the field "Agreed to WhatsApp"
in the website editor.

**Stop Contact** puts the number and email on Odoo's own block lists and blocks the button.

**Invitation**: a quiet block in the text of a service page, below what is on the screen, after 40 seconds of reading or a second
service or visit. Shown once. It waits while the chat or an offer is open.

**Notifications**: a hot visitor, or a known person who returns to a service. In Odoo and as an activity on the lead. Once in 12
hours for a visitor, 10 an hour in total. They go to the salesperson, else the default salesperson of the website, else the sales
managers.

## On the live server

- GeoIP: put `GeoLite2-City.mmdb` in `/usr/share/GeoIP/` (or set `geoip_city_db` in the configuration). Without it there is no
  country and no city.
- `proxy_mode = True` and the forwarded headers in Nginx, or every visitor has the address of the server.
- HTTPS: the cookie is then sent only over HTTPS.
- Recommended: the Python package `phonenumbers`. Without it numbers are only checked for form and length.
- Privacy page: with `sameh_ai` the text is added to `/privacy` by itself. Otherwise add
  `<t t-call="sameh_visitors.privacy_visits"/>` to your page. Have the text checked for the countries you work in.

## Limits

- Visits without JavaScript are not counted. A visit starts when somebody comes from outside or types the address.
- Another browser or device is another visitor until the person gives the same details; the contact then shows both.
- Odoo's own tests for `website.visitor` expect recording on the server and do not fit while this module is installed.

## Tests

    odoo-bin -d <database> -u sameh_visitors --test-tags /sameh_visitors --stop-after-init
