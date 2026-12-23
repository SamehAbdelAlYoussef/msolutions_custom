# Sameh AI

Helpers for the website, with Google Gemini, Claude or DeepSeek:

- **Sales assistant** (public chat): greets the visitor with a line that fits the page, answers from published pages, recommends one
  service, shows a fitting offer, then leads to WhatsApp or a short contact form (CRM lead with the page and a summary of the chat).
- **AI Studio** (backend): writes articles, services, industry pages, projects and offers in English and Arabic as unpublished drafts,
  improves existing pages with old and new side by side, and makes pictures with Gemini.
- **Content suggestions** (backend): finds problems and ideas in the published content.

## Setup

1. Install the module. It needs no key and no extra Python package.
2. Settings > Website AI: choose the provider, paste its API key, choose the model, press **Test Connection**. The button saves the page
   first, then sends one very small request to exactly this provider and model, and shows the real reason when it fails.
   Set a spend limit at the provider too: it is the only hard limit on the invoice.
3. **Work together** gives each job its own provider: chat, texts, second opinion. Pictures are always Gemini. With "Ask Another Provider",
   any other provider with a saved key is asked when the first one fails. With "One provider" nothing else is ever asked.
4. Claude needs an API key with credit from the Claude Console. A Claude or Claude Code subscription has no API key and does not work.
5. Fill in the WhatsApp number (Settings > Website, module Sameh SEO).
6. AI Studio > Website Chat > What the Assistant Reads: press **Refresh Now** and check the texts.
7. AI Studio > Website Chat > Greetings: the first words and buttons per kind of page, in both languages. No AI and no cost.
8. Read `/privacy` in both languages, switch on **Show the Assistant** and test it.

Behind Nginx, Odoo must run with `proxy_mode = True`. Without it all visitors share one address and one limit.
`limit_time_real` and the Nginx `proxy_read_timeout` should be at least 240 seconds for long texts.

The list of models is filled from the provider when a key is saved, and with **Update the List**. Prices of new models count as high until
an administrator corrects them in AI Studio > Configuration > Models and Prices.
The module calls the three services with plain HTTPS requests, without their Python packages, so it installs everywhere.

## AI Studio

1. **Create**: say in Arabic or English what you want and choose the kind. **Write It** takes one to three minutes.
2. Read both languages and the list of statements to confirm. **Change It** rewrites the draft with your remark. A second AI can check it.
3. **Accept as Unpublished Draft** creates the page. It cannot be published before **Mark as Reviewed**.
4. **Improve with AI** on articles, services and projects, or "Improve a Page Instead" in AI Studio for every other page, shows old and new side by
   side. **Replace the Text** changes the page, **Put the Old Text Back** undoes it.
5. **Picture**: only Gemini makes pictures. Without a Gemini key the tab says so. A picture is used only after **Use This Picture**.

Projects: the only facts are your words, the fields of the project and the public title and description of the client's site. Results, numbers
and quotes are never invented, but read the draft with that in mind. Projects get no picture here: they show the client's site.
A sentence with a number of years is reported in every draft.

Ten researched article ideas are loaded into Content Suggestions with the source "Article plan". Open one and press **Write It in AI Studio**.
Each comes once: a dismissed idea does not come back.

The chat also knows published projects and, when `sameh_credentials` is installed, the published certificates (certificates of completion,
never a partnership). Asked for years, it names no number and points to them.

## When the chat opens by itself

On every page, about six seconds after it opens, or sooner when the visitor moves. The panel opens once per visit; after that, and over the portrait of the home page, only the small line shows. On a phone one short line appears above the
button, only after the visitor has scrolled almost half a screen; the button itself hides while it would lie over a button of that screen.
After the visitor closes a greeting it stays quiet for ten minutes. Opening and closing the chat does not silence it. It stays quiet on contact, cart, checkout, payment, account, login and privacy pages, while a field
is in use, inside the backend preview, and it is not shown at all while a page is edited.
The sound is the message sound of Odoo Discuss. Browsers block sound before the first click or key, so for most visitors it comes with the
first answer. Visitors can mute it, and Settings can switch it off.

Its styles and script are a separate bundle that is fetched after the page is loaded and idle. It is hidden while a phone menu or a dialog is open.

## For other modules

```python
provider = env["sameh.ai.provider"]
provider._generate_json(purpose, instructions, schema, data=None, max_tokens=4000, think=False, timeout=60)  # dict that follows schema
provider._can_generate_images()  # is there a Gemini key?
provider._generate_image(prompt, aspect_ratio="16:9", name=None)  # private WebP ir.attachment
```

`instructions` are written by a developer; everything from people or pages goes in `data`. Problems raise `SamehAiError`, a `UserError`.
Every call counts in the monthly limits. A person must see the result before it is published. DeepSeek and Claude make no pictures.

## What works without a key

| Without a key | Needs a key |
|---|---|
| Automatic checks: outdated, missing meta texts, missing translation, no internal links, short page, overlap, article outside a topic, service without article | Ask AI for Ideas |
| List of published texts and its search, greetings | Ask AI for Advice |
| Review of suggestions, list of offers | Website assistant, with its contact form |

## Review before publication

Content written by AI is marked "AI draft: needs review", with the list of claims to confirm. Odoo refuses to publish it until a person
presses **Mark as Reviewed**.
The model receives the known facts (Settings) and published texts, and is told not to invent clients, numbers or credentials.
That lowers the risk but does not remove it: read every draft.

## Costs

Providers charge per token, so the cost depends on use, on the model and on current pricing. See their price lists.
The list of models holds prices for an **estimate**; update them when you change the model or when prices change.
Work stops at the monthly number of requests or the monthly estimated amount, whichever comes first (defaults 2000 and 10 USD).
Each request books its highest possible cost first and is corrected afterwards. Requests that time out keep the booking.
AI Usage lists every request. The invoice of the provider is the real figure.

## Privacy: decide this before you switch the chat on

- **Where chat text goes.** To the provider chosen in Settings: Google, Anthropic (USA) or DeepSeek (China, its policy says data is stored
  there). Check the current terms, and the law that applies to your visitors, for example the Saudi PDPL.
- **What is sent.** The visitor's question, up to six earlier messages, matching published texts, services and active offers.
  Email addresses and phone numbers that a visitor types in the chat are replaced by "[contact]" first. Other personal details are not recognised.
- **What is never sent.** The contact form: name, email, phone, need and answers go to CRM only.
- **Notice.** The chat has one short line and a link to `/privacy`. The module creates that page in both languages. Its part about the
  assistant follows the settings (who, what, how long); the rest can be edited on the website. If `/privacy` exists already, it is left alone
  and the log says so: add `<t t-call="sameh_ai.privacy_processing"/>` to it.
- **Storage in Odoo.** Conversations are kept 90 days by default, then deleted by the daily clean-up. Leads stay in CRM.
  The IP address is stored only as a keyed hash that changes every day, for the limits.
- A lead is created only after the visitor fills in the form and ticks the consent line.

## Security

- Keys are system parameters that only administrators can read. The form never shows a saved key. Logs hold host names and status codes only.
  Keys are stored unencrypted in the database, like other Odoo keys, so they are also in database backups.
- The texts are read as an anonymous visitor, so drafts, scheduled articles, restricted pages and internal data are not included.
  Page parts with a condition or a user group are left out. A changed record leaves the copy at once and returns at the next refresh.
- The model has no tools. Pages and questions are passed as data. It can only pick from six actions (search, show service, show industry, show offer,
  contact form, WhatsApp). The server checks every id and builds every address. Answers are shown as text, never as HTML.
- An answer without a source is replaced by "not found". Amounts of money, delivery times and numbers of years are filtered out as a second guard.
- Limits: 500 characters per question, 20 questions per conversation, 6 per minute and 60 per day per address,
  one question at a time per address, 4 at a time in total, 5 leads per day per address. There is no captcha.

An AI answer can still be wrong. Read AI Studio > Website Chat > Conversations now and then, and Unanswered Questions for new content ideas.
Nothing here guarantees rankings or recommendations by search engines or AI services.

## Tests

`odoo-bin -d <test database> -u sameh_ai --test-tags /sameh_ai --stop-after-init`. All calls to the providers are replaced by fakes.
The panel test needs Chrome and is skipped when Odoo cannot start it.
