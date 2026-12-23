# Sameh Growth

Lead qualification, crawler rules, an AI visibility log and one growth dashboard for the website.
Depends on `sameh_seo`, `website_crm` and `utm`.

Nothing here guarantees a ranking, a citation or a mention in an AI answer. The module records what
happened and points to the next useful piece of work.

## What it adds

| Part | Where |
|---|---|
| Request form | `/consultation` (`/ar/consultation`), optional `?service=<slug>` and `?from=/page` |
| Lead answers, visit source and score | CRM lead form (tab Request), lists, filters, Growth > Leads > Lead Sources |
| Score rules | CRM > Configuration > Lead Score Rules |
| Crawler groups | `/robots.txt` |
| List of pages for language models | `/llms.txt` |
| Contact clicks | `POST /growth/event`, Growth > Leads > Conversion Actions |
| Tracked questions and results | Growth > AI Visibility |
| Search Console figures | Growth > Search Figures |
| Dashboard and to-do list | Growth > Dashboard, Growth > To Do |
| Settings | Website > Configuration > Settings > Growth: AI Search and Crawlers |

The Growth menu is visible to website editors (`website.group_website_designer`). They see counts of
leads on the dashboard. The leads themselves still need a sales role.

## Requests and their source

The form uses Odoo's own form handling and its spam protection. Add reCAPTCHA or Cloudflare Turnstile
keys in Settings > General Settings: without keys Odoo does not check for robots.

The first page view of a session is remembered on the server: source class, host name of the referrer,
first page and campaign tags. No full referrer address and no IP is stored. Every website lead form
gets these values, `/contactus` too. Visitors cannot send them in the form.

| Class | Meaning |
|---|---|
| Search engine | Google, Bing, DuckDuckGo and others |
| AI assistant | ChatGPT, Perplexity, Copilot, Gemini, Claude and others |
| Social network, Email, Paid campaign, Another website | from the referrer or the `utm_` tags |
| Direct or not shared | no referrer. Apps often hide it, so some AI and WhatsApp visits land here |
| Not recorded | the session started in the middle of a visit, or without cookies |

Google AI Overviews and AI Mode send the same referrer as normal Google results. They are counted as
search engine: nobody can separate them from the referrer.

Contact clicks store the action, the page, the source class and the time. They hold nothing about the
person and are deleted after 25 months.

### Score

The score is the sum of the points of the rules that apply. The lead shows each rule and its points.
Rules can be edited, and every lead is updated after a change. It is separate from Odoo's own
predicted probability. The prepared points are a starting point, not a measured model: adjust them
once you know which requests became projects.

## Crawlers

`robots.txt` is extended through Odoo's own view and still includes the text from Odoo's robots.txt
editor. A crawler obeys only the group that names it, so the general rules are repeated in the added
group. A crawler you name yourself in the editor is left to your rule. On another address than the
website domain Odoo prints `Disallow: /` for everybody and the added groups are left out.

Always allowed: `OAI-SearchBot`, `ChatGPT-User`, `Claude-SearchBot`, `Claude-User`, `PerplexityBot`,
`Perplexity-User`. Googlebot and Bingbot need no group: they follow the general rules.

One switch each, allowed by default because that is what a website without a rule does: `GPTBot`,
`ClaudeBot`, `Google-Extended`, `CCBot`. OpenAI documents that search and training are controlled
separately, so blocking GPTBot does not remove the site from ChatGPT search.

Names checked on 22 December 2026:

- OpenAI: https://developers.openai.com/api/docs/bots (robots.txt may not apply to ChatGPT-User)
- Anthropic: https://support.claude.com/en/articles/8896518 (all three follow robots.txt)
- Perplexity: https://docs.perplexity.ai/guides/bots (Perplexity-User generally ignores robots.txt)
- Google: https://developers.google.com/crawling/docs/crawlers-fetchers/google-common-crawlers
- Common Crawl: https://commoncrawl.org/ccbot

robots.txt is a request, not a lock. If the hosting provider or a CDN such as Cloudflare blocks AI
bots, allow them there too.

### /sitemap.xml and blog tags

Odoo's sitemap lists only the addresses of the default language and gives no date for the home page, the
blog and the articles. This module adds every language and the date of the last change, and leaves out
blog feeds and `/website/info`. Odoo keeps the file for 12 hours. A changed page needs no action.

Pages of a blog tag (`/blog/tag/...`) repeat a few cards of the blog under the same title. They are sent
with the header `X-Robots-Tag: noindex, follow`. So is Odoo's page `/website/info`. Change
`_sg_mark_noindex` when a tag page gets its own text.

### /llms.txt

Built from the published services, industries, country pages, work and articles in every website language. It is an unofficial
proposal. No large search engine or AI company has confirmed that it improves rankings or answers. It
costs nothing to keep and can be turned off in the settings.

### IndexNow

Off by default. It tells Bing and the other members which pages changed. Google does not take part.
The key file is served at `/<key>.txt` by a public attachment. A daily job sends pages changed since
the last successful sending.

Four checks must pass before anything is sent: the setting is on, the server has the environment
variable `SAMEH_INDEXNOW=1`, the website domain, `web.base.url` and the current address are public
names (no localhost, IP address, `.test`, `staging.` and so on), and the database is not neutralized.
Tests never send. **Set the variable on the live server only.** A copy of the database elsewhere then
stays silent.

## AI visibility

The 24 questions are prepared, the results are not: every number comes from an answer you recorded.

1. Open a service in a private window without personal memory. Ask a tracked question word for word.
2. Growth > AI Visibility > Results > New. Paste the answer, say if you are mentioned, if the website
   is a source, who else is named, and if the description of you is correct.
3. Once a month is enough. Use the same questions so the months can be compared.

CSV import: columns `question,platform,date` and optionally `brand_mentioned,site_cited,cited_url,
competitors,accuracy,notes,evidence,language,market`. Competitors are separated by `;`.

Automatic checks use official APIs only (`models/visibility_provider.py`) and are off. To use them:
turn on Automatic AI Checks in the settings, add a key, then choose the API on a platform. OpenAI also
needs a model name. The weekly job is inactive: turn it on in Settings > Technical > Scheduled Actions.
Each question is a paid request. **API answers can differ from the consumer apps**, so keep API and
manual results on separate platforms, for example "OpenAI API" next to "ChatGPT". The program finds
names and links; you judge if the description is correct. The adapters follow the public documentation
and were tested with prepared answers, not with a real key.

## Dashboard and to-do rules

Search figures show the latest imported file. An empty table means no data, not zero.

| Rule | Applies when | Priority |
|---|---|---|
| Few clicks | page with 100+ impressions, position 20 or better, click rate under 2 % | 60 + impressions / 100, max 95 |
| Phrase without a page | phrase with 20+ impressions that no published page or keyword covers | 45 + impressions / 20, max 80 |
| Service without requests | 20+ page views and no lead in 90 days | 65 + views / 20, max 90 |
| Service without articles | no published related article | 40 |
| Missing search texts | no search title or description | 55 services, 45 others |
| Missing Arabic | the Arabic version has no Arabic letters | 58 services, 48 others |
| Article to review | last review older than 180 days (setting) | 35 + age, max 65 |
| Absent from AI answers | the newest result on every platform has no mention and no citation | 50 + 5 for each competitor, max 70 |
| Wrong description | the newest result is marked partly wrong or wrong | 85 |
| Questions not checked | at least one | 30 |

The list is refreshed daily and when the dashboard opens. The text is stored in the language of the
person who opened it last (English after the daily job). Solved lines disappear. "Not Needed" is
remembered. "Done" returns after a week if the fact is still true. Phrases are compared by their
words, so read the suggestion before you write a page.

## Accounts to connect (manual)

You need to sign in for all of these. Do them after the website is live on its domain and
Website > Configuration > Settings > Domain is filled in.

### Google Search Console
1. https://search.google.com/search-console > Add property > Domain, enter `sameh.ink`.
2. Copy the TXT record to the DNS of the domain, wait, press Verify. (Or choose URL prefix, take the
   HTML tag and paste the code in Odoo: Website settings > Google Search Console.)
3. Sitemaps > enter `sitemap.xml` > Submit.
4. URL inspection > enter the home page, a service and `/consultation` > Request indexing.
5. Each month: Performance > Search results > choose the date range > Export > Download CSV. Unpack the
   ZIP. In Odoo: Growth > Search Figures > Import Figures. Import `Queries.csv` and `Pages.csv`, each
   with the same dates you chose. The export holds up to 1,000 lines.

### Bing Webmaster Tools
1. https://www.bing.com/webmasters > sign in > Import from Google Search Console, or add the site.
2. For a manual check choose HTML Meta Tag and paste only the code in the Bing field of the website
   settings (module sameh_seo), then Verify.
3. Sitemaps > Submit sitemap > `https://sameh.ink/sitemap.xml`.
4. IndexNow: turn it on in the Odoo settings, save, open `https://sameh.ink/<key>.txt` to check it, set
   `SAMEH_INDEXNOW=1` for the Odoo service, restart, then press Send Now.

### Google Analytics 4
1. https://analytics.google.com > Admin > Create > Property. Time zone Cairo.
2. Data streams > Web > the website address. Copy the Measurement ID (`G-...`).
3. Odoo: Website settings > Google Analytics > paste the ID. Turn on the cookies bar there too if you
   have visitors from places that require consent.
4. `sameh_seo` sends `generate_lead` and `whatsapp_click`. After the first ones arrive, open Admin >
   Events and mark both as key events.
5. Admin > Data display > Channel groups > create a group with a channel "AI assistants", source matches
   regex `chatgpt|openai|perplexity|copilot|gemini\.google|claude\.ai`, placed above Referral.
6. Admin > Product links > Search Console links > connect the property.

### Google Tag Manager
Only needed for advertising tags or tests. Odoo already loads GA4, so do not add a second GA4 tag with
the same ID in the container: every visit would count twice.
1. https://tagmanager.google.com > create a Web container. Copy both snippets.
2. Odoo: Website > Configuration > Websites > your website: the first snippet in "Custom <head> code", the
   second in "Custom end of <body> code". Keep only the `G-` ID in the Google Analytics field.
3. Trigger for a finished request: Page View where Page Path matches `/contactus-thank-you$`.
4. Trigger for WhatsApp: Click, Just Links, where Click URL contains `wa.me`.
5. Preview, test a request, then Submit.

## CSS classes for the theme

The module ships no styling. On `/consultation`:
`sg-consultation` (page), `sg-section`, `sg-head`, `sg-title`, `sg-lead`, `sg-layout`, `sg-main`,
`sg-form`, `sg-fields`, `sg-field` with `sg-field--service --situation --version --size --timing
--description --name --company --email --phone`, `sg-label`, `sg-input`, `sg-hint`, `sg-submit`,
`sg-button`, `sg-result`, `sg-aside`, `sg-aside-title`, `sg-steps`, `sg-alt`, `sg-whatsapp`, `sg-privacy`.
Two `oe_structure` areas (`sg_consultation_top`, `sg_consultation_bottom`) take website blocks.

## Later

`sameh.search.metric` has a source value for the Search Console API. A connector only has to create the
same lines; dashboard and rules stay as they are.

## Tests

    odoo-bin -d <database> -u sameh_growth --test-tags /sameh_growth --stop-after-init
