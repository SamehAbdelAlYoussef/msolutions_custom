"""Small helpers without any database access."""
import ipaddress
import re
from urllib.parse import unquote, urlsplit

SOURCE_CLASSES = [
    ("organic", "Search engine"),
    ("ai", "AI assistant"),
    ("social", "Social network"),
    ("paid", "Paid campaign"),
    ("email", "Email"),
    ("referral", "Another website"),
    ("direct", "Direct or not shared"),
    ("unknown", "Not recorded"),
]

# Host endings. "google" is handled apart because of its country domains.
AI_HOSTS = (
    "chatgpt.com", "chat.openai.com", "perplexity.ai", "copilot.microsoft.com", "gemini.google.com",
    "bard.google.com", "claude.ai", "you.com", "chat.deepseek.com", "grok.com", "meta.ai", "chat.mistral.ai",
)
SEARCH_HOSTS = (
    "bing.com", "duckduckgo.com", "yahoo.com", "ecosia.org", "search.brave.com", "startpage.com",
    "yandex.com", "yandex.ru", "baidu.com", "qwant.com", "com.google.android.googlequicksearchbox",
)
SOCIAL_HOSTS = (
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "lnkd.in", "twitter.com", "x.com", "t.co",
    "youtube.com", "youtu.be", "tiktok.com", "threads.net", "threads.com", "reddit.com", "whatsapp.com", "wa.me",
    "telegram.org", "t.me", "snapchat.com", "pinterest.com", "com.linkedin.android",
)
GOOGLE_RE = re.compile(r"(?:www\.|m\.)?google\.(?:com|[a-z]{2}|com?\.[a-z]{2})")
PAID_MEDIUMS = {"cpc", "ppc", "paid", "paidsearch", "paid_search", "paid-search", "paidsocial", "paid_social",
                "paid-social", "display", "cpm", "ads"}


def host_of(url):
    try:
        return (urlsplit(url or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def host_in(host, endings):
    return any(host == ending or host.endswith("." + ending) for ending in endings)


def _class_of_host(host):
    # AI first: gemini.google.com is not Google Search.
    if host_in(host, AI_HOSTS):
        return "ai"
    if GOOGLE_RE.fullmatch(host) or host_in(host, SEARCH_HOSTS):
        return "organic"
    if host_in(host, SOCIAL_HOSTS):
        return "social"
    return None


def classify_source(referrer, own_host="", utm_source="", utm_medium=""):
    """One of SOURCE_CLASSES. Campaign tags win over the referrer because the
    owner of the link wrote them on purpose."""
    medium = (utm_medium or "").strip().lower()
    source = (utm_source or "").strip().lower()
    if medium in PAID_MEDIUMS:
        return "paid"
    if medium in ("email", "e-mail", "newsletter"):
        return "email"
    # ChatGPT adds utm_source=chatgpt.com to its links and often no referrer.
    by_source = _class_of_host(source) or {
        "chatgpt": "ai", "perplexity": "ai", "copilot": "ai", "gemini": "ai", "claude": "ai",
        "google": "organic", "bing": "organic", "facebook": "social", "instagram": "social",
        "linkedin": "social", "whatsapp": "social", "twitter": "social", "youtube": "social",
    }.get(source)
    if by_source:
        return by_source
    if medium in ("social", "organic"):
        return medium
    host = host_of(referrer)
    if not host:
        return "referral" if source else "direct"
    if own_host and host == own_host.lower():
        # The session began in the middle of a visit: the real source is lost.
        return "unknown"
    return _class_of_host(host) or "referral"


def clean_path(url, lang_codes=()):
    """"https://site/ar/services/x/?a=1" -> "/services/x"."""
    try:
        path = unquote(urlsplit(url or "").path)
    except ValueError:
        return "/"
    parts = [part for part in path.split("/") if part]
    if parts and parts[0] in lang_codes:
        parts = parts[1:]
    return "/" + "/".join(parts)


def is_public_host(host):
    """False for this computer, private networks and names used for tests."""
    host = (host or "").lower().strip("[]").rstrip(".")
    if not host or "." not in host:
        return False
    try:
        ipaddress.ip_address(host)
        return False  # a site known only by its number is not a published site
    except ValueError:
        pass
    labels = host.split(".")
    if labels[-1] in ("localhost", "local", "test", "example", "invalid", "internal", "lan", "home"):
        return False
    if labels[-2] == "example":
        return False
    return not any(re.fullmatch(r"(?:test|staging|stage|dev|demo|local|localhost|preprod|uat)\d*", label)
                   for label in labels[:-1])


ARABIC_RE = re.compile(r"[\u0620-\u064a]")


def has_arabic(text):
    return bool(ARABIC_RE.search(str(text or "")))


STOP_WORDS = set("""a an the of for in to and or with is are how what who which can do does i my me on
في من على الى عن مع هل ما كيف هو هي او و""".split())


def words(text):
    """Comparable words of an English or Arabic phrase."""
    text = re.sub(r"[\u064b-\u0652\u0640]", "", str(text or "").lower())
    text = re.sub("[أإآ]", "ا", text).replace("ة", "ه").replace("ى", "ي")
    result = set()
    for word in re.findall(r"\w+", text):
        if word in STOP_WORDS:
            continue
        if len(word) > 4 and word.startswith("ال"):
            word = word[2:]
        elif len(word) > 3 and word.endswith("s"):
            word = word[:-1]
        result.add(word)
    return result


def same_topic(query, phrase):
    """True when a page phrase covers at least 60 % of the query words, or the
    other way round for a short phrase that is fully inside the query."""
    left, right = words(query), words(phrase)
    if not left or not right:
        return False
    common = len(left & right)
    return common / len(left) >= 0.6 or (len(right) >= 2 and common == len(right))
