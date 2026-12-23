from lxml import html

from odoo.tests import HttpCase

BROWSER = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"


class VisitorCase(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].search([], limit=1)
        cls.website.write({"sv_on": True, "sv_invite": True, "sv_notify": True, "cookies_bar": False, "ss_person_name": "Sameh"})
        cls.repair, cls.move = cls.env["sameh.service"].create([
            {"name": "Test repair", "slug": "test-sv-repair", "is_published": True},
            {"name": "Test move", "slug": "test-sv-move", "is_published": True}])
        cls.Visitor = cls.env["website.visitor"]
        cls.Day = cls.env["sameh.visitor.day"]
        cls.before = cls.Visitor.search([]).ids

    def setUp(self):
        super().setUp()
        self.new_browser()

    def new_browser(self, agent=BROWSER):
        self.authenticate(None, None)
        self.opener.cookies.clear()
        self.authenticate(None, None)
        self.opener.headers.update({"User-Agent": agent, "Origin": self.base_url()})
        self.number = 0

    def read(self, path, seconds=None, referrer=None, **values):
        """What a browser does: load the page, report it, and report it again when leaving."""
        self.number += 1
        key = "%016x" % (self.number + id(self) % 10**9 * 1000)
        page = self.url_open(path, headers={"Referer": referrer} if referrer else None)
        self.url_open("/sv/p", data={"k": key, "u": path, **values})
        if seconds is not None:
            self.url_open("/sv/p", data={"k": key, "u": path, "t": str(seconds), "d": "80"})
        self.env.invalidate_all()
        return page

    @property
    def visitor(self):
        return self.Visitor.search([("id", "not in", self.before)])

    def leave_number(self, phone="50 123 4567", country="base.sa", agree="1", **values):
        block = html.fromstring(self.url_open("/sv/ask?u=/services/test-sv-repair").text)
        data = {
            "csrf_token": block.xpath("//input[@name='csrf_token']/@value")[0], "u": "/services/test-sv-repair", "name": "Mona Test",
            "phone": phone, "country": str(self.env.ref(country).id), "agree": agree, **values}
        answer = self.url_open("/sv/leave", data=data).json()
        self.env.invalidate_all()
        return answer
