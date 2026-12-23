import json

from markupsafe import Markup

from odoo import _, models
from odoo.tools.json import scriptsafe


class Website(models.Model):
    _inherit = "website"

    def _search_get_details(self, search_type, order, options):
        result = super()._search_get_details(search_type, order, options)
        if search_type in ("si_industries", "all"):
            result.append(self.env["sameh.industry"]._search_get_detail(self, order, options))
        return result

    def get_suggested_controllers(self):
        return super().get_suggested_controllers() + [
            (_("Industries"), self.env["ir.http"]._url_for("/industries"), "sameh_industry"),
        ]

    def _ss_jsonld(self, main_object=None, breadcrumbs=None):
        """An industry page describes a service for that industry, with its questions."""
        result = super()._ss_jsonld(main_object, breadcrumbs)
        if getattr(main_object, "_name", None) != "sameh.industry" or len(main_object) != 1:
            return result
        industry = main_object.sudo()
        data = json.loads(str(result)) if result else {"@context": "https://schema.org", "@graph": []}
        nodes = self._ss_ld_service(industry)
        nodes[0]["name"] = industry.h1 or industry.name
        nodes[0]["audience"] = {"@type": "BusinessAudience", "name": industry.name}
        for node in data["@graph"]:
            if node["@type"] == "WebPage":
                node["mainEntity"] = {"@id": nodes[0]["@id"]}
        data["@graph"] = nodes + data["@graph"]
        return Markup(scriptsafe.dumps(data, ensure_ascii=False))
