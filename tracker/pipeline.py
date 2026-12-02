"""Orchestration: fetch every source -> raw_items -> gate -> classify -> rounds."""
import json
import traceback
from pathlib import Path

from . import CONFIG, claude_cli, db
from .classify import classify_fallback, classify_with_claude, gate
from .parse import keyword_focus, keyword_sectors
from .sources import edgar, feeds, yc


def load_config():
    cfg = json.loads((CONFIG / "config.json").read_text())
    local = CONFIG / "config.local.json"
    if local.exists():
        cfg.update(json.loads(local.read_text()))
    return cfg


def _ingest(con, name, gen):
    started, fetched, new, err = db.now_iso(), 0, 0, None
    try:
        for item in gen:
            fetched += 1
            if db.insert_raw(con, item):
                new += 1
            if fetched % 50 == 0:
                con.commit()
    except Exception as e:  # noqa: BLE001  one bad source never stops the run
        err = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    db.log_run(con, name, started, fetched, new, err)
    con.commit()
    print(f"  {name:<14} fetched={fetched:<5} new={new:<5} {('ERROR ' + err) if err else ''}")
    return new


def fetch_all(con, cfg, since_days=2, only=None):
    from . import agents
    steps = {
        "edgar": lambda: edgar.fetch(cfg.get("edgar", {}), since_days=since_days),
        "rss": lambda: feeds.fetch_rss(cfg),
        "gnews": lambda: feeds.fetch_gnews(cfg),
        "hn": lambda: feeds.fetch_hn(cfg, since_days=since_days),
        "yc": lambda: yc.fetch(cfg, since_days=max(since_days, 30)),
        "agent_sweep": lambda: agents.sweep(cfg, days=max(since_days, 2)),
    }
    enabled = cfg.get("sources", list(steps))
    for name in steps:
        if (only and name not in only) or (not only and name not in enabled):
            continue
        if name == "agent_sweep" and not claude_cli.available(cfg):
            print("  agent_sweep    skipped (claude CLI not found)")
            continue
        _ingest(con, name, steps[name]())


def _record_from(row, res):
    title_text = f"{row['title']} {row['body'] or ''}"
    sectors = res.get("sectors") or keyword_sectors(title_text)
    focus = res.get("focus")
    if focus is None:
        focus = keyword_focus(sectors)
    extra = json.loads(row["extra"]) if row["extra"] else {}
    src_name = res.get("source_name") or extra.get("site") or row["source"]
    return {**res, "sectors": sectors, "focus": focus,
            "announced_on": res.get("announced_on") or row["published_at"],
            "source_url": res.get("source_url") or row["url"], "source_name": src_name}


def process(con, cfg, limit=None):
    """Gate + classify all 'new' raw items, merge into rounds."""
    rows = con.execute("SELECT * FROM raw_items WHERE status='new' ORDER BY id").fetchall()
    cands = []
    for r in rows:
        st = gate(r)
        con.execute("UPDATE raw_items SET status=? WHERE id=?", (st, r["id"]))
        if st == "candidate":
            cands.append(r)
    con.commit()
    cands = con.execute("SELECT * FROM raw_items WHERE status='candidate' ORDER BY id").fetchall()
    if limit:
        cands = cands[:limit]

    # structured sources (YC, agent sweep) need no LLM pass
    structured = [r for r in cands if r["extra"] and "structured" in json.loads(r["extra"])]
    unstructured = [r for r in cands if r not in structured]
    made = 0
    for r in structured:
        rec = dict(json.loads(r["extra"])["structured"])
        kt = rec.pop("keyword_text", None)
        if kt and not rec.get("sectors"):
            rec["sectors"] = keyword_sectors(kt)
        if db.upsert_round(con, _record_from(r, rec), r["id"]):
            made += 1
        con.execute("UPDATE raw_items SET status='classified' WHERE id=?", (r["id"],))
    con.commit()

    use_llm = claude_cli.available(cfg)
    batch = int(cfg.get("classify_batch", 25))
    for i in range(0, len(unstructured), batch):
        chunk = unstructured[i:i + batch]
        results = {}
        if use_llm:
            try:
                results = classify_with_claude(cfg, chunk)
            except Exception as e:  # noqa: BLE001
                print(f"  claude classify failed ({e}); using regex fallback for this batch")
        for j, r in enumerate(chunk):
            res = results.get(j) or classify_fallback(r)
            if res.get("is_funding_event") and res.get("company"):
                if db.upsert_round(con, _record_from(r, res), r["id"]):
                    made += 1
                status = "classified"
            else:
                status = "irrelevant"
            con.execute("UPDATE raw_items SET status=? WHERE id=?", (status, r["id"]))
        con.commit()
        print(f"  classified {min(i + batch, len(unstructured))}/{len(unstructured)}")
    return made


def import_seed(con, folder):
    n = 0
    for f in sorted(Path(folder).glob("*.json")):
        try:
            recs = json.loads(f.read_text())
        except ValueError as e:
            print(f"  skip {f.name}: {e}")
            continue
        for rec in recs:
            if not isinstance(rec, dict) or not rec.get("company"):
                continue
            item = {
                "source": "research_backfill", "external_id": f"{f.stem}|{rec['company']}|{rec.get('stage')}|{rec.get('announced_on')}",
                "url": rec.get("source_url"), "title": rec.get("summary") or rec.get("description") or rec["company"],
                "body": rec.get("notes"), "published_at": rec.get("announced_on"), "extra": {"structured": rec},
            }
            db.insert_raw(con, item)
            row = con.execute("SELECT * FROM raw_items WHERE source=? AND external_id=?",
                              (item["source"], item["external_id"])).fetchone()
            if row["status"] != "new":
                continue
            r2 = dict(rec)
            if r2.get("focus") is None:
                r2["focus"] = keyword_focus(r2.get("sectors") or [])
            if db.upsert_round(con, _record_from(row, r2), row["id"]):
                n += 1
            con.execute("UPDATE raw_items SET status='classified' WHERE id=?", (row["id"],))
        con.commit()
        print(f"  imported {f.name}")
    return n
