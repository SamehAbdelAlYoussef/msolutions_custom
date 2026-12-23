from odoo import http
from odoo.addons.website_blog.controllers.main import WebsiteBlog
from odoo.http import request


class SamehBlog(WebsiteBlog):

    @http.route()
    def blog_post(self, blog, blog_post, **kwargs):
        if blog_post.canonical_url:
            request.ss_canonical_url = blog_post.canonical_url
        return super().blog_post(blog, blog_post, **kwargs)

    @http.route("/blog/go/<string:key>", type="http", auth="public", website=True, sitemap=False, readonly=True)
    def blog_go(self, key, **kwargs):
        """Fixed short address of an article, for places that cannot know its id."""
        post = request.env["blog.post"]._ss_by_key(key)
        if not post:
            raise request.not_found()
        return request.redirect(request.env["ir.http"]._url_for(post.website_url), code=301)
