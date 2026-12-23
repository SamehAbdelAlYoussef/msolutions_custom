"""Everything that touches a client's website from the server."""
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import requests
from lxml import html

MAX_REDIRECTS = 5
MAX_PAGE = 600_000
AGENT = "Mozilla/5.0 OdooSitePreview/1.0"


class LinkError(Exception):
    """code: address, private, unreachable, status"""

    def __init__(self, code, detail=""):
        super().__init__(detail or code)
        self.code, self.detail = code, str(detail)


def check_public(url):
    """Only http and https on their usual ports, only public addresses."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise LinkError("address") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc or port not in (None, 80, 443):
        raise LinkError("address")
    try:
        found = socket.getaddrinfo(parts.hostname, port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise LinkError("unreachable", "DNS") from None
    if not found or not all(_is_public(item[4][0]) for item in found):
        raise LinkError("private")


def _is_public(address):
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


def _peer(response):
    """The address that really answered; a name can change after the check."""
    connection = getattr(response.raw, "_connection", None) or getattr(response.raw, "connection", None)
    sock = getattr(connection, "sock", None)
    return sock.getpeername()[0] if sock else None


def fetch(url, body=False):
    """(final url, headers, first part of the page)"""
    session = requests.Session()
    session.trust_env = False
    for _step in range(MAX_REDIRECTS + 1):
        check_public(url)
        try:
            with session.get(url, timeout=(4, 10), stream=True, allow_redirects=False,
                             headers={"User-Agent": AGENT, "Accept": "text/html"}) as response:
                peer = _peer(response)
                if peer and not _is_public(peer):
                    raise LinkError("private")
                if response.is_redirect:
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status_code >= 400:
                    raise LinkError("status", response.status_code)
                content = b""
                if body:
                    for chunk in response.iter_content(32_768):
                        content += chunk
                        if len(content) >= MAX_PAGE:
                            break
                return url, response.headers, content
        except (requests.RequestException, OSError) as error:
            raise LinkError("unreachable", type(error).__name__) from None
    raise LinkError("unreachable", "redirects")


def refusal(url, headers, host):
    """The header that keeps ``host`` from showing the page in a frame, or
    None. frame-ancestors wins over X-Frame-Options, as in browsers."""
    if urlsplit(url).scheme != "https":
        return "http"
    seen = False
    for policy in headers.get("Content-Security-Policy", "").split(","):
        for directive in policy.split(";"):
            words = directive.lower().split()
            if words and words[0] == "frame-ancestors":
                seen = True
                if not any(_source_allows(word, host) for word in words[1:]):
                    return "frame-ancestors"
                break
    if not seen and any(value.strip().lower() in ("deny", "sameorigin")
                        for value in headers.get("X-Frame-Options", "").split(",")):
        return "X-Frame-Options"
    return None


def _source_allows(source, host):
    if source in ("*", "https:"):
        return True
    name = source.split("://")[-1].split("/")[0].split(":")[0]
    return name == host or (name.startswith("*.") and host.endswith(name[1:]))


def page_facts(content):
    """What the page says about itself: name, description, language."""
    try:
        root = html.fromstring(content, parser=html.HTMLParser(encoding="utf-8"))
    except (ValueError, AssertionError, TypeError):
        return {}

    def meta(*names):
        for name in names:
            for value in root.xpath("//meta[@property=$n or @name=$n]/@content", n=name):
                if value.strip():
                    return " ".join(value.split())
        return ""

    title = " ".join(" ".join(root.xpath("//head/title[1]//text()")).split())
    return {
        "name": (meta("og:site_name") or title)[:120],
        "summary": meta("description", "og:description")[:400],
        "lang": (root.get("lang") or "").replace("_", "-").split("-")[0].lower()[:5],
    }
