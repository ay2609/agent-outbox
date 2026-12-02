"""Claude research agents (headless Claude Code with web tools) on your plan's usage:
- sweep:  find rounds announced in the last N days that feeds may have missed
- refine: fill gaps (website, what they build, investors) and re-score focus on high-interest rounds
"""
import json
from datetime import date, timedelta

from . import claude_cli
from .classify import RECORD_SPEC

SWEEP_SEGMENTS = [
    "robotics, humanoids, physical AI / robot foundation models, autonomy, drones",
    "hardware, semiconductors/chips, embedded systems, sensors/lidar, edge AI, defense and space hardware",
    "AI research labs and foundation-model / AI-infrastructure startups",
    "the largest pre-seed and seed rounds in any sector",
    "Series A and Series B rounds in any sector",
]


def sweep(cfg, days=2, segments=None):
    since = (date.today() - timedelta(days=days)).isoformat()
    for seg in segments or cfg.get("sweep_segments", SWEEP_SEGMENTS):
        prompt = f"""Today is {date.today().isoformat()}. Use WebSearch and WebFetch to find startup funding rounds
ANNOUNCED on or after {since} in this segment: {seg}.
Include pre-seed, seed, Series A, Series B (and later rounds, grants, venture debt) - anything showing a startup just
received money. Prefer roundup/listing pages (finsmes.com, techcrunch.com/category/venture, news.crunchbase.com,
eu-startups.com, therobotreport.com, tech.eu) to cover many rounds quickly. Only include rounds a page you opened
states; use null for unknown fields; never invent. Aim for 15-40 rounds.

Return ONLY a JSON array of records. {RECORD_SPEC}
Also include "source_url" (page stating it) and "source_name"."""
        try:
            text = claude_cli.run(cfg, prompt, model=cfg.get("sweep_model", "sonnet"),
                                  tools=["WebSearch", "WebFetch"], timeout=1500)
            records = claude_cli.extract_json(text)
        except Exception as e:  # noqa: BLE001
            print(f"  sweep [{seg[:40]}] failed: {e}")
            continue
        for r in records if isinstance(records, list) else []:
            if not isinstance(r, dict) or not r.get("company"):
                continue
            yield {
                "source": "agent_sweep",
                "external_id": f"{r.get('company')}|{r.get('stage')}|{r.get('announced_on')}",
                "url": r.get("source_url"),
                "title": r.get("summary") or f"{r.get('company')} raises {r.get('stage')}",
                "body": r.get("description"),
                "published_at": r.get("announced_on"),
                "extra": {"structured": r},
            }


def refine(cfg, con, limit=30):
    """Fill in missing details for interesting rounds using web research."""
    rows = con.execute(
        """SELECT r.id, c.id AS cid, c.name, c.domain, c.description, r.stage, r.amount_usd, r.announced_on,
                  r.lead_investors, r.investors, r.focus, r.sources
           FROM rounds r JOIN companies c ON c.id=r.company_id
           WHERE r.focus >= ? AND (c.domain IS NULL OR c.description IS NULL OR r.lead_investors='[]' OR r.stage='unknown')
             AND COALESCE(r.announced_on, substr(r.first_seen,1,10)) >= date('now','-45 days')
           ORDER BY r.focus DESC, r.amount_usd DESC LIMIT ?""",
        (float(cfg.get("refine_min_focus", 0.5)), limit),
    ).fetchall()
    if not rows:
        return 0
    items = [dict(r) for r in rows]
    prompt = f"""Today is {date.today().isoformat()}. For each startup funding round below, use WebSearch/WebFetch to
verify and fill in missing facts: company website, one-line description of what they build, stage, amount (USD),
announcement date, lead investors and other investors, HQ country. Re-score "focus" per the spec. Never invent; keep
null when you cannot confirm.

Return ONLY a JSON array with one object per input, including "round_id" (copy from input) plus the record fields.
{RECORD_SPEC}
Also include "source_url" and "source_name" for the best page you used.

Input:
{json.dumps(items, default=str)}"""
    out = claude_cli.extract_json(claude_cli.run(cfg, prompt, model=cfg.get("refine_model", "opus"),
                                                 tools=["WebSearch", "WebFetch"], timeout=2400))
    return apply_refined(con, out)


def apply_refined(con, out):
    """Apply refined records (from the refine agent) to rounds/companies. Returns number updated."""
    n = 0
    for o in out if isinstance(out, list) else []:
        rid = o.get("round_id")
        if not rid:
            continue
        r = con.execute("SELECT company_id, sources FROM rounds WHERE id=?", (rid,)).fetchone()
        if not r:
            continue
        if o.get("drop"):
            con.execute("DELETE FROM rounds WHERE id=?", (rid,))
            n += 1
            continue
        site = o.get("website")
        if site:
            site = site.lower().replace("https://", "").replace("http://", "").split("/")[0]
            site = site[4:] if site.startswith("www.") else site
        con.execute(
            """UPDATE companies SET domain=COALESCE(?, domain), description=COALESCE(?, description),
               hq_country=COALESCE(?, hq_country) WHERE id=?""",
            (site, o.get("description"), o.get("hq_country"), r["company_id"]),
        )
        sets, args = [], []
        for k in ("stage", "amount_usd", "announced_on", "summary"):
            if o.get(k):
                sets.append(f"{k}=?")
                args.append(o[k])
        for k in ("lead_investors", "investors", "sectors"):
            if o.get(k):
                sets.append(f"{k}=?")
                args.append(json.dumps(o[k]))
        if "amount_usd" in o and o["amount_usd"] is None and o.get("verified"):
            sets.append("amount_usd=NULL")  # verified that the disclosed figure was wrong/unknown
        if o.get("focus") is not None:
            sets.append("focus=?")
            args.append(float(o["focus"]))
        if o.get("verified"):
            sets.append("verified=1")
        if o.get("source_url"):
            srcs = json.loads(r["sources"] or "[]")
            if o["source_url"] not in {x.get("url") for x in srcs if isinstance(x, dict)}:
                srcs.insert(0, {"name": o.get("source_name") or "source", "url": o["source_url"]})
                sets.append("sources=?")
                args.append(json.dumps(srcs))
        if sets:
            con.execute(f"UPDATE rounds SET {', '.join(sets)}, updated_at=datetime('now') WHERE id=?", (*args, rid))
            n += 1
    con.commit()
    return n
