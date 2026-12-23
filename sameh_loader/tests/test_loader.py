from lxml import html

from odoo.tests import HttpCase, tagged

LEAVES = """
(async () => {
    const root = document.documentElement;
    const until = performance.now() + 6000;
    while (document.getElementById("sl") && performance.now() < until) {
        await new Promise((r) => setTimeout(r, 50));
    }
    if (document.getElementById("sl") || /\\bsl-/.test(root.className)) {
        throw new Error("the loader is still there");
    }
    %s
    console.log("test successful");
})();
"""


@tagged("post_install", "-at_install", "sameh_loader")
class TestLoader(HttpCase):
    def _loader(self, url):
        page = self.url_open(url)
        self.assertEqual(page.status_code, 200)
        tree = html.fromstring(page.content)
        self.assertTrue(tree.xpath("//div[@id='wrapwrap']"))
        return tree.xpath("//div[@id='sl']")

    def test_markup(self):
        """On public pages, inline, and without a request of its own."""
        (box,) = self._loader("/")
        self.assertFalse(box.xpath(".//img | .//link | .//script[@src]"))
        source = html.tostring(box, encoding="unicode")
        self.assertNotIn("url(", source)
        self.assertNotIn("&amp;", source)
        self.assertLess(len(source), 20000)

    def test_not_on_login_or_editor(self):
        self.assertFalse(self._loader("/web/login"))
        self.authenticate("admin", "admin")
        self.assertFalse(self._loader("/?enable_editor=1"))

    def test_arabic(self):
        lang = self.env["res.lang"]._activate_lang("ar_001")
        self.env["website"].get_current_website().language_ids += lang
        (box,) = self._loader("/%s/" % lang.url_code)
        self.assertIn("سامح عبدالعال", box.text_content())
        self.assertIn("--s:-1", box.get("style"))

    def test_shows_once(self):
        """First page: full loader. Next page of the visit: one line of light."""
        self.browser_js("/", LEAVES % """
    const page = new DOMParser().parseFromString(await (await fetch("/")).text(), "text/html");
    // As after a click on a link of this website.
    Object.defineProperty(document, "referrer", { value: location.origin + "/work" });
    const next = document.createRange().createContextualFragment(page.getElementById("sl").outerHTML);
    document.body.prepend(next);
    if (!root.classList.contains("sl-by") || root.classList.contains("sl-on")) {
        throw new Error("the full loader started twice: " + root.className);
    }
    await new Promise((r) => setTimeout(r, 1200));
    if (document.getElementById("sl")) {
        throw new Error("the light did not leave");
    }
""")

    def test_leaves_with_errors(self):
        """Broken scripts on the page, and a main picture that never arrives."""
        website = self.env["website"].get_current_website()
        # The listener only keeps the errors out of the test browser's own report.
        website.custom_code_head = "<script>window.addEventListener('error', (ev) => ev.preventDefault());</script><script>throw new Error('broken head script');</script>"
        website.custom_code_footer = "<script>Object.defineProperty(HTMLImageElement.prototype, 'complete', {get() { return false; }}); undefinedFunction();</script>"
        self.browser_js("/", LEAVES % "")
