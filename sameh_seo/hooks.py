import logging

from lxml import etree

_logger = logging.getLogger(__name__)

# Standard field names of /contactus (sent by email) -> the CRM lead fields.
CONTACT_FIELDS = {"name": "contact_name", "company": "partner_name", "subject": "name"}


def post_init_hook(env):
    """Make the standard contact form create a CRM lead.

    Out of the box Odoo 19 sends /contactus as an email, even with website_crm.
    Only the untouched standard form is changed: once the form was edited to
    another action, it stays as it is.
    """
    for website in env["website"].search([]):
        View = env["ir.ui.view"].with_context(website_id=website.id, lang="en_US")
        view = View.search(
            [("key", "=", "website.contactus"), ("website_id", "in", (False, website.id))],
            order="website_id", limit=1,
        )
        if not view:
            continue
        root = etree.fromstring(view.arch_db)
        forms = root.xpath("//form[@id='contactus_form'][@data-model_name='mail.mail']")
        if not forms:
            _logger.info("sameh_seo: the contact form of %s was customised, left as is", website.name)
            continue
        form = forms[0]
        form.set("data-model_name", "crm.lead")
        for node in form.xpath(".//input[@name]"):
            name = node.get("name")
            if name in CONTACT_FIELDS:
                node.set("name", CONTACT_FIELDS[name])
            elif name == "email_to":
                block = node.xpath("ancestor::div[contains(@class, 's_website_form_field')]")
                if block:
                    block[0].getparent().remove(block[0])
        view.write({"arch_db": etree.tostring(root, encoding="unicode")})
