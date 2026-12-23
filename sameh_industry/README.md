# sameh_industry

Two things for the sameh.ink website:

1. Industry pages: `/industries` and `/industries/<slug>`.
2. Header menus that open a wide panel with pictures: Services and Industries.

## Header menus

The menu stays a normal Odoo menu with a normal address. Rename it, move it or
delete it in the menu editor (Site > Menu Editor). The field *Picture Panel*
(`sameh_dynamic`) in Website > Configuration > Menus (developer mode) decides
what its panel shows: all services, all industries, or nothing.

- The panel is built at every page view from the published records. A new
  service appears by itself.
- Texts: the name, and *Text in the Menu* of the service or industry. When it is empty
  the start of the summary is used. Pictures: the image of the record.
- The link keeps its address, so search engines follow it. A click opens the
  panel; "All services" in the panel opens the page. Ctrl/Cmd + click opens a new tab.
- Without a published record, with its own child menus, or placed inside another
  menu, it is shown as Odoo shows any menu.
- Odoo's own mega menu flag is not used: it stores fixed content and replaces the
  address by `#`. Existing mega menus keep working.

Template: `sameh_industry.submenu` inherits `website.submenu`.

## Industry pages

Website > Site > Content > Industries: list, kanban and form. "+ New" on the
website has *Industry*. Texts can be edited on the page itself. The heading and
introduction of the list are in Site > Content > About and List Pages, page `industries-index`.
Unpublished or unknown addresses give a real 404; a changed address of a
published page gets a 301. Structured data: `Service` with its audience,
`FAQPage`, `BreadcrumbList`. Service and project pages link back.

## Installation

Install the module (`-i sameh_industry`). On a website that already has a Services
menu, the installation, once:

- switches on the picture panel for the menu with the address `/services`,
- adds *Industries* right after it,
- creates the industry pages of `content/industries/*.json` whose address does not exist yet,
- fills *Text in the Menu* of the known services where it is empty.

Menu names, their order and other menus do not change. Updating the module repeats
none of this. If the Services menu was changed into a mega menu or has another
address, set *Picture Panel* by hand.

Arabic texts are loaded only when Arabic (`ar_001`) is active before the installation.

*Trade and distribution* and *Retail* are drafts without a project: finish or delete them.

Uninstalling removes the industry pages and the menus with the address `/industries`.

## Tests

`odoo-bin -d <database> -u sameh_industry --test-tags /sameh_industry --stop-after-init`
