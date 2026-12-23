# Client Testimonials

Collects client reviews, lets the owner approve them, and shows them on the website as a slider.

Menu: **Website > Site > Content > Client Reviews**.

## Add a review by hand
1. **New**: name, role, company, photo, logo and the client's own words. Note where it came from under *Internal Note*.
2. **Approve**, then **Publish**. Make sure the client agreed to publication.
3. To translate, use the language button on each field. An untranslated review is shown in its original language.

## Ask for a review by link
1. **New**, type the client's name, save, then **Create Review Link**.
2. Copy the link and send it yourself. The module never sends anything.
3. The client writes the review (English or Arabic), may add a photo and a logo, and must agree to publication. The link works once and for 14 days.
4. The review comes back as *Received*. Check it, then **Approve** and **Publish**.

The client's text replaces what was typed on that record before.

## Put the block on a page
In the website editor: **Blocks > People > Client Reviews**. In a view, an empty section is enough and keeps the page editable:

```xml
<section class="s_sameh_testimonials" data-snippet="s_sameh_testimonials" data-name="Client Reviews"></section>
```

The reviews are filled in by the server at each rendering, so their text is in the HTML. The page never stores a copy.

## Samples
Three records marked *Sample* show website editors what the block looks like. Visitors never see them and they cannot be published. As soon as one real review is published, editors see the real ones too. With no published review, visitors get no block at all.

## No review stars for search engines
The module does not output `Review` or `AggregateRating` data. Google does not show review stars when a business marks up reviews of itself on its own site ("self-serving reviews"), so the markup would bring nothing.

## Security
- Visitors can read only published, approved, non-sample records. The internal note, the link and the consent date are not readable by them.
- Uploads: PNG, JPG or WebP, 4 MB each, decoded and drawn again as a new PNG.
- Wrong links and refused forms are counted by address with Odoo's own login cooldown settings (`base.login_cooldown_after`, `base.login_cooldown_duration`). Like Odoo's, the counter is per server process.
