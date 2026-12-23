from odoo import SUPERUSER_ID, api

# First words before this version -> new words (English, Arabic). A greeting the owner changed is kept.
TEXTS = {
    "Hello, I am Sameh's AI assistant. Tell me what you want to run better in your business and I will show you how Odoo can do it.": (
        'Hello and welcome! What do you want to run better in your business: sales, stock, invoices or something else?',
        'أهلًا بك! ما الذي تريد تحسينه في شركتك أولًا: المبيعات، المخزون، الفواتير، أم شيء آخر؟'),
    "Hello, I am Sameh's AI assistant. Ask me about Odoo, the services or a problem you have now.": (
        'Hello and welcome! What do you need in Odoo: a new system, a change, or help with a problem?',
        'أهلًا بك! ما الذي تحتاجه في أودو: نظام جديد، تعديل، أم حل مشكلة؟'),
}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    arabic = [code for code, _name in env["res.lang"].get_installed() if code.startswith("ar")]
    for greeting in env["sameh.ai.greeting"].with_context(active_test=False, lang="en_US").search([]):
        if greeting.text in TEXTS:
            english, translated = TEXTS[greeting.text]
            greeting.text = english
            for code in arabic:
                greeting.with_context(lang=code).text = translated
