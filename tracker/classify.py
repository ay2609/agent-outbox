"""Turn raw items into structured rounds: cheap keyword gate, then Claude (headless) in batches.
Falls back to regex extraction when the Claude CLI is unavailable."""
import json

from . import claude_cli
from .parse import (company_from_headline, extract_amount_usd, extract_stage, keyword_focus, keyword_sectors,
                    looks_like_funding)

SECTORS = ["robotics", "humanoids", "physical_ai", "autonomy", "drones", "defense", "hardware", "semiconductors",
           "embedded", "edge_ai", "sensors", "ml_research", "foundation_models", "ai_infra", "space", "energy",
           "biotech", "medtech", "software", "fintech", "other"]
STAGES = ["pre_seed", "seed", "series_a", "series_b", "series_c_plus", "growth", "grant", "debt", "unknown"]

RECORD_SPEC = f"""Each record is a JSON object with keys:
"company" (str), "website" (str|null), "description" (one line: what they build),
"sectors" (list from {SECTORS}), "stage" (one of {STAGES}),
"amount_usd" (number|null; convert other currencies roughly), "announced_on" ("YYYY-MM-DD"|null),
"lead_investors" (list of str), "investors" (list of str), "hq_country" (str|null),
"focus" (0..1: how strongly this is robotics / hardware / embedded / chips / sensors / drones / autonomy /
physical AI / ML-research-lab work; pure software or fintech ~0.1, AI infra ~0.5, robotics or chips ~0.9+),
"summary" (one sentence: who raised what from whom, for what)."""


def gate(row):
    """Return 'candidate' | 'irrelevant' for a raw item (no LLM)."""
    extra = json.loads(row["extra"]) if row["extra"] else {}
    if row["source"] in ("edgar_formd", "yc", "agent_sweep"):
        return "candidate"
    text = f"{row['title']} {row['body'] or ''}"
    if extra.get("funding_only"):
        return "candidate" if looks_like_funding(row["title"]) or looks_like_funding(text[:600]) else "irrelevant"
    return "candidate" if looks_like_funding(row["title"]) else "irrelevant"


def _item_text(row):
    extra = json.loads(row["extra"]) if row["extra"] else {}
    if row["source"] == "edgar_formd":
        e = extra
        return (f"SEC Form D filing (filed {row['published_at']}). Issuer: {e.get('issuer')}. Industry group: {e.get('industry')}. "
                f"Location: {e.get('city')}, {e.get('state')}. Incorporated: {e.get('year_of_inc')}. Amendment: {e.get('is_amendment')}. "
                f"Securities: {e.get('securities')}. Total offering: {e.get('total_offering')}. Amount sold: {e.get('total_sold')}. "
                f"Investors so far: {e.get('investors')}. Related people: {[p['name'] for p in e.get('people', [])]}. URL: {row['url']}")
    return f"[{row['source']}] {row['published_at']} | {row['title']} | {(row['body'] or '')[:900]} | URL: {row['url']}"


def classify_with_claude(cfg, rows):
    lines = "\n".join(f"#{i}: {_item_text(r)}" for i, r in enumerate(rows))
    prompt = f"""You sort startup funding news for a tracker. For each numbered item decide if it reports that a
specific private company just received money (equity round of any stage, SAFE, grant, venture debt, accelerator
investment, or an SEC Form D showing money raised by an operating company). Funds raising LPs, public companies,
acquisitions, layoffs, opinion pieces and roundups of many companies are NOT events (but you may still extract
any single clearly-stated round from a roundup headline).

For SEC Form D items: infer stage from amount and age (under ~$4M and recently incorporated -> pre_seed/seed;
$4M-$20M -> seed or series_a; larger -> series_a+), use amount_sold as amount_usd, and use your knowledge of the
issuer name to guess sectors/focus (keep focus <= 0.3 if you cannot tell what the company does).

Return ONLY a JSON array, one object per item, in order: {{"i": <item number>, "is_funding_event": bool, ...record}}.
{RECORD_SPEC}

Items:
{lines}"""
    out = claude_cli.extract_json(claude_cli.run(cfg, prompt, model=cfg.get("classify_model", "sonnet"), timeout=600))
    return {int(o.get("i", -1)): o for o in out if isinstance(o, dict)}


def classify_fallback(row):
    extra = json.loads(row["extra"]) if row["extra"] else {}
    if row["source"] == "edgar_formd":
        sold = extra.get("total_sold") or 0
        if sold <= 0 or extra.get("is_amendment"):
            return {"is_funding_event": False}
        return {
            "is_funding_event": True, "company": extra.get("issuer"), "stage": "unknown", "amount_usd": sold,
            "announced_on": row["published_at"], "sectors": [], "focus": 0.15, "hq_country": "US",
            "summary": f"Form D: ${sold:,.0f} sold ({extra.get('industry')}).",
        }
    text = f"{row['title']} {row['body'] or ''}"
    company = company_from_headline(row["title"])
    if not company:
        return {"is_funding_event": False}
    sectors = keyword_sectors(text)
    return {
        "is_funding_event": True, "company": company, "stage": extract_stage(row["title"] + " " + (row["body"] or "")[:400]),
        "amount_usd": extract_amount_usd(row["title"]) or extract_amount_usd((row["body"] or "")[:600]),
        "announced_on": row["published_at"], "sectors": sectors, "focus": keyword_focus(sectors),
        "summary": row["title"],
    }
