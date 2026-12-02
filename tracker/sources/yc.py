"""Y Combinator directory via the yc-oss mirror (refreshed daily). Every YC company has
received YC's standard investment, so newly launched companies count as fresh seed money."""
import time

from .. import http

URL = "https://yc-oss.github.io/api/companies/all.json"


def fetch(cfg, since_days=30):
    cutoff = time.time() - since_days * 86400
    for c in http.get(URL, as_json=True):
        launched = c.get("launched_at") or 0
        if launched < cutoff:
            continue
        tags = ", ".join(c.get("tags") or [])
        yield {
            "source": "yc",
            "external_id": c.get("slug") or c.get("name"),
            "url": c.get("url") or f"https://www.ycombinator.com/companies/{c.get('slug')}",
            "title": f"{c.get('name')} ({c.get('batch')}) joins Y Combinator: {c.get('one_liner') or ''}",
            "body": f"{c.get('long_description') or ''} Industry: {c.get('industry')}. Tags: {tags}.",
            "published_at": time.strftime("%Y-%m-%d", time.gmtime(launched)) if launched else None,
            "extra": {"structured": {
                "company": c.get("name"), "website": c.get("website"), "description": c.get("one_liner"),
                "stage": "seed", "amount_usd": None, "announced_on": time.strftime("%Y-%m-%d", time.gmtime(launched)) if launched else None,
                "lead_investors": ["Y Combinator"], "investors": ["Y Combinator"],
                "hq_country": (c.get("regions") or [None])[0], "source_name": f"YC {c.get('batch')}",
                "source_url": c.get("url") or f"https://www.ycombinator.com/companies/{c.get('slug')}",
                "keyword_text": f"{c.get('one_liner')} {c.get('long_description')} {c.get('industry')} {tags}",
            }},
        }
