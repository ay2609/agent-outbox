"""RSS/Atom feeds (news sites + Google News searches) and Hacker News (Algolia)."""
import html
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

from .. import http

_TAG = re.compile(r"<[^>]+>")


def _clean(s):
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", s or ""))).strip()


def _date(s):
    if not s:
        return None
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError):
        m = re.match(r"\d{4}-\d{2}-\d{2}", s)
        return m.group(0) if m else None


def parse_feed(xml_text):
    root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    items = []
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    for it in root.iter("item"):  # RSS
        items.append({
            "title": _clean(it.findtext("title")),
            "url": (it.findtext("link") or "").strip(),
            "guid": (it.findtext("guid") or it.findtext("link") or "").strip(),
            "body": _clean(it.findtext("encoded") or it.findtext("description"))[:3000],
            "published_at": _date(it.findtext("pubDate") or it.findtext("date")),
            "source_name": _clean(it.findtext("source")) or None,
        })
    for it in root.iter("entry"):  # Atom
        link = it.find("link")
        href = link.get("href") if link is not None else ""
        items.append({
            "title": _clean(it.findtext("title")),
            "url": href,
            "guid": (it.findtext("id") or href).strip(),
            "body": _clean(it.findtext("content") or it.findtext("summary"))[:3000],
            "published_at": _date(it.findtext("published") or it.findtext("updated")),
            "source_name": None,
        })
    return items


def fetch_rss(cfg):
    for feed in cfg.get("rss", []):
        name, url = feed["name"], feed["url"]
        for it in parse_feed(http.get(url)):
            yield {
                "source": f"rss:{name}", "external_id": it["guid"] or it["url"], "url": it["url"],
                "title": it["title"], "body": it["body"], "published_at": it["published_at"],
                "extra": {"funding_only": feed.get("funding_only", False), "site": name},
            }


def fetch_gnews(cfg):
    window = cfg.get("gnews_window", "2d")
    for q in cfg.get("gnews_queries", []):
        url = f"https://news.google.com/rss/search?q={quote_plus(q + ' when:' + window)}&hl=en-US&gl=US&ceid=US:en"
        for it in parse_feed(http.get(url)):
            yield {
                "source": "gnews", "external_id": it["guid"] or it["url"], "url": it["url"],
                "title": it["title"], "body": it["body"], "published_at": it["published_at"],
                "extra": {"query": q, "site": it.get("source_name")},
            }


def fetch_hn(cfg, since_days=2):
    since = int(time.time()) - since_days * 86400
    for q in cfg.get("hn_queries", ["raised seed", "raises series", "Launch HN"]):
        url = (f"https://hn.algolia.com/api/v1/search_by_date?query={quote_plus(q)}&tags=story"
               f"&numericFilters=created_at_i>{since}&hitsPerPage=100")
        data = http.get(url, as_json=True)
        for h in data.get("hits", []):
            yield {
                "source": "hn", "external_id": h["objectID"],
                "url": h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}",
                "title": h.get("title") or "", "body": _clean(h.get("story_text"))[:2000],
                "published_at": (h.get("created_at") or "")[:10],
                "extra": {"points": h.get("points"), "hn": f"https://news.ycombinator.com/item?id={h['objectID']}"},
            }
