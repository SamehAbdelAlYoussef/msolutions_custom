from odoo import fields, models


class Website(models.Model):
    _inherit = "website"

    def _support_categories(self):
        self.ensure_one()
        return self.env["helpdesk.ticket.category"].sudo().search([
            ("show_in_portal", "=", True),
            ("company_id", "in", [False, self.company_id.id]),
        ])

    def support_problem_types(self):
        """Problem types for the form, each with the articles a visitor can read now."""
        self.ensure_one()
        types = []
        categories = self._support_categories()
        keys = categories.get_external_id()
        for category in categories:
            posts = self._support_posts(category.support_articles or "")
            types.append({
                "id": category.id,
                "key": keys[category.id].rpartition(".")[2].removeprefix("category_"),
                "name": category.name,
                "articles": [{"name": post.name, "url": post.website_url} for post in posts],
            })
        return types

    def _support_posts(self, keys):
        """Only published posts, in the given order; nothing when there is no blog."""
        if "blog.post" not in self.env:
            return []
        ids = []
        for key in filter(None, (part.strip() for part in keys.split(","))):
            if key.isdigit():
                ids.append(int(key))
            elif "." in key:
                model, res_id = self.env["ir.model.data"].sudo()._xmlid_to_res_model_res_id(key)
                if model == "blog.post":
                    ids.append(res_id)
        posts = self.env["blog.post"].sudo().search([
            ("id", "in", ids),
            ("is_published", "=", True),
            ("post_date", "<=", fields.Datetime.now()),
        ] + self.website_domain())
        return posts.sorted(lambda post: ids.index(post.id))

    def support_service_links(self):
        """The larger jobs that have a page of their own; empty when there is none."""
        if "sameh.service" not in self.env:
            return []
        slugs = ["odoo-support", "odoo-performance", "odoo-migration", "odoo-e-invoicing"]
        services = self.env["sameh.service"].sudo().search(
            [("slug", "in", slugs), ("is_published", "=", True)])
        return [{"name": service.name, "url": service.website_url}
                for service in services.sorted(lambda s: slugs.index(s.slug))]
