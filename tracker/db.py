"""SQLite storage: raw items, companies, rounds, runs."""
import json
import sqlite3
from datetime import date, datetime, timezone

from . import DB_PATH
from .parse import name_key, normalize_domain

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_items (
  id           INTEGER PRIMARY KEY,
  source       TEXT NOT NULL,
  external_id  TEXT NOT NULL,
  url          TEXT,
  title        TEXT,
  body         TEXT,
  published_at TEXT,
  fetched_at   TEXT NOT NULL,
  status       TEXT NOT NULL DEFAULT 'new',   -- new | candidate | classified | irrelevant | error
  extra        TEXT,                          -- JSON (e.g. parsed Form D fields)
  UNIQUE (source, external_id)
);
CREATE INDEX IF NOT EXISTS raw_status ON raw_items(status);

CREATE TABLE IF NOT EXISTS companies (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  name_key    TEXT NOT NULL UNIQUE,
  domain      TEXT,
  description TEXT,
  sectors     TEXT DEFAULT '[]',
  hq_country  TEXT,
  first_seen  TEXT
);
CREATE INDEX IF NOT EXISTS company_domain ON companies(domain);

CREATE TABLE IF NOT EXISTS rounds (
  id             INTEGER PRIMARY KEY,
  company_id     INTEGER NOT NULL REFERENCES companies(id),
  stage          TEXT DEFAULT 'unknown',
  amount_usd     REAL,
  announced_on   TEXT,
  lead_investors TEXT DEFAULT '[]',
  investors      TEXT DEFAULT '[]',
  focus          REAL DEFAULT 0,      -- 0..1 relevance to robotics/hardware/embedded/ML research
  sectors        TEXT DEFAULT '[]',
  summary        TEXT,
  sources        TEXT DEFAULT '[]',   -- JSON list of {name,url}
  evidence       TEXT DEFAULT '[]',   -- raw_items ids
  first_seen     TEXT,
  updated_at     TEXT,
  starred        INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS rounds_date ON rounds(announced_on);

CREATE TABLE IF NOT EXISTS runs (
  id         INTEGER PRIMARY KEY,
  started_at TEXT,
  finished_at TEXT,
  source     TEXT,
  fetched    INTEGER DEFAULT 0,
  new_items  INTEGER DEFAULT 0,
  error      TEXT
);
"""

STAGE_ORDER = ["pre_seed", "seed", "series_a", "series_b", "series_c_plus", "growth", "grant", "debt", "unknown"]


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path=None):
    con = sqlite3.connect(str(path or DB_PATH), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(rounds)")}
    if "verified" not in cols:
        con.execute("ALTER TABLE rounds ADD COLUMN verified INTEGER DEFAULT 0")
    return con


# ---------- raw items ----------

def insert_raw(con, item):
    """Insert a raw item; returns True when it is new."""
    cur = con.execute(
        """INSERT OR IGNORE INTO raw_items (source, external_id, url, title, body, published_at, fetched_at, extra)
           VALUES (?,?,?,?,?,?,?,?)""",
        (
            item["source"], str(item["external_id"]), item.get("url"), item.get("title"),
            item.get("body"), item.get("published_at"), now_iso(),
            json.dumps(item["extra"]) if item.get("extra") is not None else None,
        ),
    )
    return cur.rowcount == 1


def log_run(con, source, started, fetched, new_items, error=None):
    con.execute(
        "INSERT INTO runs (started_at, finished_at, source, fetched, new_items, error) VALUES (?,?,?,?,?,?)",
        (started, now_iso(), source, fetched, new_items, error),
    )


# ---------- companies + rounds ----------

def _jl(v):
    if v is None:
        return []
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return [v] if v else []
    return [x for x in v if x]


def _union(a, b):
    out = list(_jl(a))
    seen = {str(x).lower() for x in out}
    for x in _jl(b):
        if str(x).lower() not in seen:
            out.append(x)
            seen.add(str(x).lower())
    return out


def get_or_create_company(con, name, domain=None, description=None, sectors=None, hq_country=None):
    key = name_key(name)
    if not key:
        return None
    domain = normalize_domain(domain)
    row = con.execute("SELECT * FROM companies WHERE name_key=?", (key,)).fetchone()
    if row is None and domain:
        row = con.execute("SELECT * FROM companies WHERE domain=?", (domain,)).fetchone()
    if row is None:
        cur = con.execute(
            "INSERT INTO companies (name, name_key, domain, description, sectors, hq_country, first_seen) VALUES (?,?,?,?,?,?,?)",
            (name.strip(), key, domain, description, json.dumps(_jl(sectors)), hq_country, now_iso()),
        )
        return cur.lastrowid
    con.execute(
        """UPDATE companies SET domain=COALESCE(domain, ?), description=COALESCE(description, ?),
           hq_country=COALESCE(hq_country, ?), sectors=? WHERE id=?""",
        (domain, description, hq_country, json.dumps(_union(row["sectors"], sectors)), row["id"]),
    )
    return row["id"]


def _days_apart(a, b):
    try:
        return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)
    except (TypeError, ValueError):
        return 0  # unknown date: treat as same window


def upsert_round(con, rec, evidence_id=None):
    """rec keys: company, website, description, sectors, stage, amount_usd, announced_on,
    lead_investors, investors, hq_country, source_url, source_name, focus, summary.
    Merges with an existing round of the same company within 60 days (and compatible stage)."""
    cid = get_or_create_company(
        con, rec.get("company") or "", rec.get("website"), rec.get("description"),
        rec.get("sectors"), rec.get("hq_country"),
    )
    if cid is None:
        return None
    stage = rec.get("stage") or "unknown"
    if stage not in STAGE_ORDER:
        stage = "unknown"
    ann = rec.get("announced_on")
    src = {"name": rec.get("source_name") or "", "url": rec.get("source_url") or ""}

    match = None
    for r in con.execute("SELECT * FROM rounds WHERE company_id=? ORDER BY id DESC", (cid,)):
        same_stage = r["stage"] == stage or "unknown" in (r["stage"], stage)
        if same_stage and _days_apart(r["announced_on"], ann) <= 60:
            match = r
            break

    if match is None:
        cur = con.execute(
            """INSERT INTO rounds (company_id, stage, amount_usd, announced_on, lead_investors, investors, focus,
               sectors, summary, sources, evidence, first_seen, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                cid, stage, rec.get("amount_usd"), ann, json.dumps(_jl(rec.get("lead_investors"))),
                json.dumps(_jl(rec.get("investors"))), float(rec.get("focus") or 0),
                json.dumps(_jl(rec.get("sectors"))), rec.get("summary") or rec.get("description"),
                json.dumps([src] if src["url"] or src["name"] else []),
                json.dumps([evidence_id] if evidence_id else []), now_iso(), now_iso(),
            ),
        )
        return cur.lastrowid

    m = match
    sources = _jl(m["sources"])
    if (src["url"] or src["name"]) and src["url"] not in {s.get("url") for s in sources if isinstance(s, dict)}:
        sources.append(src)
    # prefer the earliest announcement date, a known stage, the larger disclosed amount
    new_ann = min([d for d in (m["announced_on"], ann) if d] or [None])
    new_stage = m["stage"] if m["stage"] != "unknown" else stage
    amounts = [a for a in (m["amount_usd"], rec.get("amount_usd")) if a]
    con.execute(
        """UPDATE rounds SET stage=?, amount_usd=?, announced_on=?, lead_investors=?, investors=?, focus=?,
           sectors=?, summary=COALESCE(summary, ?), sources=?, evidence=?, updated_at=? WHERE id=?""",
        (
            new_stage, max(amounts) if amounts else None, new_ann,
            json.dumps(_union(m["lead_investors"], rec.get("lead_investors"))),
            json.dumps(_union(m["investors"], rec.get("investors"))),
            max(float(m["focus"] or 0), float(rec.get("focus") or 0)),
            json.dumps(_union(m["sectors"], rec.get("sectors"))),
            rec.get("summary") or rec.get("description"), json.dumps(sources),
            json.dumps(_union(m["evidence"], [evidence_id] if evidence_id else [])), now_iso(), m["id"],
        ),
    )
    return m["id"]


def query_rounds(con, days=None, stage=None, focus_min=None, q=None, sector=None, limit=2000):
    sql = """SELECT r.*, c.name AS company, c.domain, c.description, c.hq_country
             FROM rounds r JOIN companies c ON c.id = r.company_id WHERE 1=1"""
    args = []
    if days:
        sql += " AND (r.announced_on >= date('now', ?) OR (r.announced_on IS NULL AND r.first_seen >= date('now', ?)))"
        args += [f"-{int(days)} days"] * 2
    if stage:
        stages = stage.split(",")
        sql += f" AND r.stage IN ({','.join('?' * len(stages))})"
        args += stages
    if focus_min is not None:
        sql += " AND r.focus >= ?"
        args.append(float(focus_min))
    if sector:
        sql += " AND r.sectors LIKE ?"
        args.append(f'%"{sector}"%')
    if q:
        sql += " AND (c.name LIKE ? OR c.description LIKE ? OR r.summary LIKE ? OR r.investors LIKE ? OR r.lead_investors LIKE ?)"
        args += [f"%{q}%"] * 5
    sql += " ORDER BY COALESCE(r.announced_on, substr(r.first_seen,1,10)) DESC, r.amount_usd DESC LIMIT ?"
    args.append(int(limit))
    out = []
    for r in con.execute(sql, args):
        d = dict(r)
        for k in ("lead_investors", "investors", "sectors", "sources", "evidence"):
            d[k] = _jl(d.get(k))
        out.append(d)
    return out
