#!/usr/bin/env python3
"""Check the JSON content files. Runs without Odoo.

    python validate.py                 every file under ../content
    python validate.py a.json b.json   only these files (links are still
                                       checked against the whole folder)

Exit code 1 when there is at least one ERROR. WARNING lines do not fail.
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

CONTENT = Path(__file__).resolve().parent.parent / "content"
SERVICES = {
    "odoo-support", "odoo-implementation", "odoo-development", "odoo-integration",
    "odoo-e-invoicing", "odoo-migration", "odoo-performance",
    "odoo-website-development", "erp-consulting", "ai-solutions", "custom-software",
}
WORKS = {"tatpack", "relief-center", "taqat-prop", "silkway-tourism", "manager-solutions",
         "supplies-pack"}
POSTS = {
    "support-guide", "support-odoo-slow", "support-internal-server-error",
    "support-emails-not-sending", "support-access-rights-error",
    "support-stock-valuation-mismatch", "dev-guide", "dev-custom-module",
    "dev-owl-framework", "dev-api-integration", "erp-guide", "erp-zatca-odoo",
    "erp-eta-odoo", "erp-upgrade-18-to-19",
    "erp-company-system", "erp-excel-to-erp", "erp-odoo-cost", "erp-choose-odoo-partner",
}
PAGES = {"home", "services", "work", "about", "contact", "blog", "countries"}
COUNTRIES = {
    "saudi-arabia": "SA", "egypt": "EG", "iraq": "IQ", "qatar": "QA",
    "united-arab-emirates": "AE", "jordan": "JO", "syria": "SY",
}
TARGETS = {"service": SERVICES, "work": WORKS, "post": POSTS, "page": PAGES, "country": set(COUNTRIES)}
TOKEN_RE = re.compile(r"\{\{\s*([a-z]+)\s*:\s*([a-z0-9-]+)\s*\}\}")
BLOCK_TAGS = {"h2", "h3", "p", "li", "oli", "quote", "note", "code"}
INLINE_TAGS = {"a", "strong", "em", "code"}
INTENTS = {"informational", "commercial", "transactional"}
SEO = {"meta_title", "meta_description"}
KEYWORDS = {"primary_keyword", "secondary_keywords", "search_intent"}

# kind: (required keys, optional keys, translated text keys)
SCHEMA = {
    "services": (
        {"key", "name", "h1", "summary", "sequence", "blocks", "faq", "related_services", "cta"} | SEO | KEYWORDS,
        {"icon", "related_work"},
        ["name", "h1", "summary", "cta", "meta_title", "meta_description", "primary_keyword"],
    ),
    "work": (
        {"key", "name", "h1", "summary", "sequence", "blocks", "related_services"} | SEO,
        {"client_sector", "country", "odoo_version", "url"},
        ["name", "h1", "summary", "meta_title", "meta_description"],
    ),
    "posts": (
        {"key", "pillar", "name", "teaser", "tags", "blocks", "related_services", "related_posts"} | SEO | KEYWORDS,
        {"subtitle"},
        ["name", "teaser", "meta_title", "meta_description", "primary_keyword"],
    ),
    "pages": (
        {"key", "h1", "summary", "blocks"} | SEO,
        set(),
        ["h1", "summary", "meta_title", "meta_description"],
    ),
}
SCHEMA["countries"] = (
    SCHEMA["services"][0] | {"country_code"},
    SCHEMA["services"][1] | {"related_posts"},
    SCHEMA["services"][2],
)
KEYS = {
    "countries": set(COUNTRIES),
    "services": SERVICES, "work": WORKS, "posts": POSTS,
    "pages": {"about", "services-index", "work-index", "countries-index"},
}

# The owner wants no years of experience on the site: neither "3 years" nor
# dates that give the same number. Odoo's own support policy may be quoted.
NUMBER = (r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|"
          r"ثلاث|ثلاثة|أربع|أربعة|خمس|خمسة|ست|ستة|سبع|سبعة|ثماني|ثمانية|تسع|تسعة|عشر|عشرة)")
YEARS_RE = re.compile(
    r"\b%s\s*\+?[\s-]*years?\b|\byears of (?:\w+ )?experience|%s\s*\+?\s*(?:سنوات|سنين|أعوام|سنة|عاما|عامًا)"
    r"|سنتين|سنتان|عامين|سنوات (?:من )?(?:ال)?خبرة" % (NUMBER, NUMBER), re.I)
YEARS_ALLOWED_RE = re.compile(r"major version|closed ones|إصدار رئيسي|العمليات المغلقة", re.I)
PERIOD_RE = re.compile(
    r"\bsince (?:\w+ )?20\d\d|\b(?:from|between) 20\d\d (?:to|and) |\(20\d\d\s*(?:to|-|–|إلى|حتى)"
    r"|منذ (?:عام )?20\d\d|(?:من|بين) 20\d\d (?:إلى|و)", re.I)
FIRST_PERSON_RE = re.compile(r"\bI\b|\bmy\b|\bfreelance|\bexperience|أعمل|عملت|خبرة|خبرتي|مستقل|\(20\d\d")


def experience_years(text):
    """The first sentence that tells how long Sameh has worked, or None."""
    for sentence in re.split(r"(?<=[.!?؟])\s+|\n", re.sub(r"<[^>]+>", "", text)):
        if YEARS_RE.search(sentence) and not YEARS_ALLOWED_RE.search(sentence):
            return sentence
        if PERIOD_RE.search(sentence) and FIRST_PERSON_RE.search(sentence):
            return sentence
    return None


def check_years(report, where, value):
    if isinstance(value, dict):
        for name, item in value.items():
            check_years(report, "%s.%s" % (where, name), item)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            check_years(report, "%s[%d]" % (where, index), item)
    elif isinstance(value, str):
        found = experience_years(value)
        if found:
            report.error(where, "no years of experience on the site: %r" % found[:90])


class _Tags(HTMLParser):
    """Collect the inline tags, and complain about broken nesting."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags, self.hrefs, self.stack, self.problems = [], [], [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.stack.append(tag)
        if tag not in INLINE_TAGS:
            self.problems.append("tag <%s> is not allowed inside a block" % tag)
        for name, value in attrs:
            if tag == "a" and name == "href":
                self.hrefs.append(value or "")
            elif tag == "a" and name in ("title", "rel", "target"):
                pass
            else:
                self.problems.append('attribute %s on <%s> is not allowed' % (name, tag))
        if tag == "a" and not any(name == "href" for name, _v in attrs):
            self.problems.append("<a> without href")

    def handle_startendtag(self, tag, attrs):
        self.problems.append("self-closing <%s/> is not allowed" % tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.problems.append("</%s> closes nothing" % tag)
        else:
            self.stack.pop()


def parse_inline(text):
    parser = _Tags()
    parser.feed(text)
    parser.close()
    if parser.stack:
        parser.problems.append("unclosed tag: %s" % ", ".join(parser.stack))
    return parser


def _norm(text):
    return re.sub(r"\s+", " ", text).strip().casefold()


class Report:
    def __init__(self):
        self.errors, self.warnings = [], []

    def error(self, where, text):
        self.errors.append("ERROR   %s: %s" % (where, text))

    def warn(self, where, text):
        self.warnings.append("WARNING %s: %s" % (where, text))


def check_pair(report, where, value, lists=False):
    kind = list if lists else str
    if not isinstance(value, dict) or set(value) != {"en", "ar"}:
        report.error(where, 'must be exactly {"en": ..., "ar": ...}')
        return False
    ok = True
    for lang in ("en", "ar"):
        item = value[lang]
        if not isinstance(item, kind) or not item or (kind is str and not item.strip()):
            report.error(where, "%s is empty or has the wrong type" % lang)
            ok = False
        elif lists and not all(isinstance(x, str) and x.strip() for x in item):
            report.error(where, "%s must be a list of non-empty texts" % lang)
            ok = False
    if ok and not lists and re.search("[\u0600-\u06ff]", value["en"]):
        report.warn(where, "Arabic letters in the English text")
    if ok and not lists and not re.search("[\u0600-\u06ff]", value["ar"]):
        report.warn(where, "no Arabic letters in the Arabic text")
    return ok


def check_inline(report, where, pair, known):
    parsed = {lang: parse_inline(pair[lang]) for lang in ("en", "ar")}
    for lang, result in parsed.items():
        for problem in result.problems:
            report.error("%s.%s" % (where, lang), problem)
        for href in result.hrefs:
            token = TOKEN_RE.fullmatch(href)
            if token:
                kind, key = token.groups()
                if kind not in known or key not in known[kind]:
                    report.error("%s.%s" % (where, lang), "unknown link token %s" % href)
            elif not href.startswith("https://"):
                report.error("%s.%s" % (where, lang), "href %r: use a {{type:key}} token or an https URL" % href)
        text = pair[lang]
        for found in re.finditer(r"\{\{.*?\}\}", text):
            if found.group(0) not in result.hrefs:
                report.error("%s.%s" % (where, lang), "token outside an href: %s" % found.group(0))
    if sorted(parsed["en"].tags) != sorted(parsed["ar"].tags):
        report.error(where, "tags differ, en=%s ar=%s" % (parsed["en"].tags, parsed["ar"].tags))
    elif sorted(parsed["en"].hrefs) != sorted(parsed["ar"].hrefs):
        report.error(where, "links differ, en=%s ar=%s" % (parsed["en"].hrefs, parsed["ar"].hrefs))


def check_blocks(report, where, blocks, known):
    if blocks == [] and where.endswith("-index.json"):
        return  # a list page may have no text under the list
    if not isinstance(blocks, list) or not blocks:
        report.error(where, "blocks must be a non-empty list")
        return
    seen = {}
    for index, block in enumerate(blocks):
        here = "%s.blocks[%d]" % (where, index)
        if not isinstance(block, dict):
            report.error(here, "must be an object")
            continue
        tag = block.get("tag")
        if tag not in BLOCK_TAGS:
            report.error(here, "unknown tag %r" % tag)
            continue
        if tag == "code":
            if not isinstance(block.get("en"), str) or not block["en"].strip():
                report.error(here, "code needs a text in en")
            if set(block) - {"tag", "en"}:
                report.error(here, 'code takes only "tag" and "en"')
            continue
        extra = set(block) - {"tag", "en", "ar"}
        if extra:
            report.error(here, "unknown keys: %s" % ", ".join(sorted(extra)))
        pair = {k: v for k, v in block.items() if k != "tag"}
        pair = {k: v for k, v in pair.items() if k in ("en", "ar")}
        if not check_pair(report, here, pair):
            continue
        check_inline(report, here, pair, known)
        source, target = _norm(pair["en"]), _norm(pair["ar"])
        if source in seen and seen[source] != target:
            report.error(here, "the same English text already has another translation: %r" % pair["en"][:60])
        seen[source] = target


def check_item(report, path, kind, data, known):
    where = "%s/%s" % (kind, path.name)
    if not isinstance(data, dict):
        report.error(where, "the file must hold one object")
        return
    check_years(report, where, data)
    required, optional, texts = SCHEMA[kind]
    for key in sorted(required - set(data)):
        report.error(where, "missing key %s" % key)
    for key in sorted(set(data) - required - optional):
        report.error(where, "unknown key %s" % key)
    key = data.get("key")
    if key != path.stem:
        report.error(where, "key %r does not match the file name" % key)
    if key not in KEYS[kind]:
        report.warn(where, "key %r is not in the contract list" % key)
    for name in texts:
        if name in data and check_pair(report, "%s.%s" % (where, name), data[name]):
            for lang in ("en", "ar"):
                if "<" in data[name][lang] or "{{" in data[name][lang]:
                    report.error("%s.%s.%s" % (where, name, lang), "plain text only, no HTML or tokens")
    for name in ("subtitle", "client_sector", "country"):
        value = data.get(name)
        if value and isinstance(value, dict):
            check_pair(report, "%s.%s" % (where, name), value)
        elif value and name == "subtitle":
            report.error("%s.%s" % (where, name), 'must be {"en": ..., "ar": ...}')
    for name, limit in (("meta_title", 60), ("meta_description", 155)):
        value = data.get(name)
        if isinstance(value, dict):
            for lang in ("en", "ar"):
                size = len(value.get(lang) or "")
                if size > limit:
                    report.error("%s.%s.%s" % (where, name, lang), "%d characters, the limit is %d" % (size, limit))
    if data.get("url") and not str(data["url"]).startswith("https://"):
        report.error(where, "url must start with https://")
    if "sequence" in data and not isinstance(data["sequence"], int):
        report.error(where, "sequence must be a whole number")
    if kind == "countries":
        code = data.get("country_code")
        if not isinstance(code, str) or not re.fullmatch("[A-Za-z]{2}", code):
            report.error(where, "country_code must be two letters")
        elif COUNTRIES.get(key) not in (None, code.upper()):
            report.error(where, "country_code of %s is %s" % (key, COUNTRIES[key]))
    if kind in ("services", "posts", "countries"):
        if data.get("search_intent") not in INTENTS:
            report.error(where, "search_intent must be one of %s" % ", ".join(sorted(INTENTS)))
        if "secondary_keywords" in data:
            check_pair(report, where + ".secondary_keywords", data["secondary_keywords"], lists=True)
    for name, target in (("related_services", "service"), ("related_work", "work"), ("related_posts", "post")):
        for item in data.get(name) or []:
            if item not in known[target]:
                report.error("%s.%s" % (where, name), "unknown key %r" % item)
            elif item == key:
                report.error("%s.%s" % (where, name), "links to itself")
    if kind == "posts":
        pillar = data.get("pillar")
        if pillar and pillar not in known["post"]:
            report.error(where, "unknown pillar %r" % pillar)
        if pillar == key:
            report.error(where, "a pillar post has pillar null")
        if not isinstance(data.get("tags"), list):
            report.error(where, "tags must be a list")
        for index, tag in enumerate(data.get("tags") or []):
            check_pair(report, "%s.tags[%d]" % (where, index), tag)
    if kind in ("services", "countries"):
        for index, faq in enumerate(data.get("faq") or []):
            here = "%s.faq[%d]" % (where, index)
            if not isinstance(faq, dict) or set(faq) != {"q", "a"}:
                report.error(here, "must be exactly {q, a}")
                continue
            if check_pair(report, here + ".q", faq["q"]) and "<" in faq["q"]["en"] + faq["q"]["ar"]:
                report.error(here + ".q", "a question is plain text only")
            if check_pair(report, here + ".a", faq["a"]):
                check_inline(report, here + ".a", faq["a"], known)
    check_blocks(report, where, data.get("blocks"), known)


def read(path, report=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        if report:
            report.error("%s/%s" % (path.parent.name, path.name), "cannot read: %s" % error)
        return None


def validate(paths=None, content=CONTENT):
    """Return (errors, warnings, number of files checked)."""
    report = Report()
    everything = sorted(p for kind in SCHEMA for p in (content / kind).glob("*.json"))
    known = {
        name: keys | {p.stem for p in everything if p.parent.name == folder}
        for (name, keys), folder in zip(TARGETS.items(), ("services", "work", "posts", "-", "countries"))
    }
    chosen = [Path(p).resolve() for p in paths] if paths else everything
    for path in chosen:
        kind = path.parent.name
        if kind not in SCHEMA:
            report.error(path.name, "must be in content/services, work, posts, countries or pages")
            continue
        data = read(path, report)
        if data is not None:
            check_item(report, path, kind, data, known)
    # One primary keyword per page and language, over the whole site.
    owners = {}
    for path in everything:
        data = read(path)
        pair = data.get("primary_keyword") if isinstance(data, dict) else None
        if isinstance(pair, dict):
            for lang in ("en", "ar"):
                if isinstance(pair.get(lang), str):
                    owners.setdefault((lang, _norm(pair[lang])), []).append(path)
    for (lang, keyword), files in owners.items():
        if len(files) > 1 and any(p.resolve() in chosen or p in chosen for p in files):
            report.error("keywords", "primary keyword %r (%s) is used by %s" % (
                keyword, lang, ", ".join("%s/%s" % (p.parent.name, p.name) for p in files)))
    return report.errors, report.warnings, len(chosen)


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    errors, warnings, count = validate(argv or None)
    for line in warnings + errors:
        print(line)
    print("%d files checked, %d errors, %d warnings" % (count, len(errors), len(warnings)))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
