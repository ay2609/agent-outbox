"""Text helpers: funding detection, amount/stage extraction, name normalization, keyword sectors."""
import re
from urllib.parse import urlparse

# ---------- names / domains ----------

_SUFFIX = re.compile(
    r"\b(inc|incorporated|corp|corporation|co|company|llc|l\.l\.c|ltd|limited|gmbh|ag|sa|sas|bv|plc|pbc|"
    r"technologies|technology|labs|lab|ai|robotics|holdings|group|the)\b\.?",
    re.I,
)


def name_key(name):
    s = (name or "").lower().replace("&", " and ")
    s = re.sub(r"\(.*?\)", " ", s)
    s = _SUFFIX.sub(" ", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    if not s:  # name was only suffix words, e.g. "Robotics AI"
        s = re.sub(r"[^a-z0-9]+", "", (name or "").lower())
    return s


def normalize_domain(url):
    if not url:
        return None
    u = url.strip().lower()
    if "://" not in u:
        u = "http://" + u
    host = urlparse(u).netloc.split(":")[0]
    host = host[4:] if host.startswith("www.") else host
    return host or None


# ---------- funding detection ----------

FUND_VERB = re.compile(
    r"\b(raises?|raised|raising|secures?|secured|closes?|closed|lands?|landed|bags?|nabs?|snags?|scores?|"
    r"gets?|receives?|announces?|completes?|emerges? from stealth|banks?|attracts?|pulls? in)\b",
    re.I,
)
FUND_NOUN = re.compile(
    r"(pre-?seed|seed|series\s+[a-h]\b|funding|financing|investment|round|venture debt|grant|backing|capital)", re.I
)
MONEY = re.compile(
    r"(?P<cur>US\$|\$|€|£|¥|₹|C\$|A\$|S\$|CHF\s?|SEK\s?|EUR\s?|USD\s?|GBP\s?|INR\s?|Rs\.?\s?)?\s?"
    r"(?P<num>\d+(?:[.,]\d+)?)\s?(?P<mult>billion|bn|b|million|mn|mio|m|thousand|k|crore|cr|lakh)\b"
    r"(?:\s?(?P<cur2>USD|EUR|GBP|dollars|euros|pounds))?",
    re.I,
)
FX = {"$": 1, "us$": 1, "usd": 1, "dollars": 1, "€": 1.08, "eur": 1.08, "euros": 1.08, "£": 1.27, "gbp": 1.27,
      "pounds": 1.27, "¥": 0.0067, "₹": 0.012, "inr": 0.012, "rs": 0.012, "rs.": 0.012, "c$": 0.72, "a$": 0.65,
      "s$": 0.74, "chf": 1.13, "sek": 0.095}
MULT = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "mio": 1e6, "m": 1e6,
        "thousand": 1e3, "k": 1e3, "crore": 1e7, "cr": 1e7, "lakh": 1e5}


def looks_like_funding(text):
    t = text or ""
    return bool(FUND_VERB.search(t) and (FUND_NOUN.search(t) or MONEY.search(t)))


def extract_amount_usd(text):
    """Largest money mention in text, converted to USD (rough FX)."""
    best = None
    for m in MONEY.finditer(text or ""):
        cur = (m.group("cur") or m.group("cur2") or "").strip().lower()
        if not cur:
            continue  # bare "5M" is too ambiguous (users, downloads)
        try:
            num = float(m.group("num").replace(",", "."))
        except ValueError:
            continue
        val = num * MULT[m.group("mult").lower()] * FX.get(cur, 1)
        if best is None or val > best:
            best = val
    return best


def extract_stage(text):
    t = (text or "").lower()
    if re.search(r"pre-?seed", t):
        return "pre_seed"
    m = re.search(r"series\s+([a-h])\b", t)
    if m:
        letter = m.group(1)
        return {"a": "series_a", "b": "series_b"}.get(letter, "series_c_plus")
    if re.search(r"\bseed\b", t):
        return "seed"
    if re.search(r"venture debt|credit facility|debt financing|loan", t):
        return "debt"
    if re.search(r"\bgrant\b|sbir|sttr", t):
        return "grant"
    if re.search(r"growth (round|equity)|pre-ipo", t):
        return "growth"
    return "unknown"


_COMPANY_HEAD = re.compile(
    r"^(?P<name>[A-Z0-9][\w.&'’\-]*(?:\s+[A-Z0-9][\w.&'’\-]*){0,4}?)(?:,\s[^,]{3,60},)?\s+"
    r"(?i:raises?|secures?|closes?|lands?|bags?|nabs?|snags?|gets?|receives?|banks?|announces?|emerges?|completes?|scores?)\b"
)


def company_from_headline(title):
    """Best-effort company name from 'Acme Robotics raises $5M seed' style headlines."""
    t = re.sub(r"^(exclusive|scoop|breaking)[:\s-]+", "", (title or "").strip(), flags=re.I)
    m = _COMPANY_HEAD.match(t)
    return m.group("name").strip() if m else None


# ---------- sectors / focus ----------

SECTOR_TERMS = {
    "robotics": r"robot|cobot|manipulat|gripper|end effector|exoskeleton|automation cell|pick-and-place",
    "humanoids": r"humanoid|biped|legged",
    "physical_ai": r"physical ai|embodied|world model|robot foundation model|vla\b|vision-language-action",
    "autonomy": r"autonomous|self-driving|autonomy|adas|av stack",
    "drones": r"drone|uav|uas\b|evtol|unmanned",
    "defense": r"defen[cs]e|military|dod\b|national security|counter-drone|munition",
    "hardware": r"hardware|device|manufactur|actuator|motor|battery|wearable|3d print",
    "semiconductors": r"semiconductor|chip|silicon|asic|fpga|wafer|photonic|fab\b|tapeout|risc-v",
    "embedded": r"embedded|firmware|microcontroller|mcu\b|rtos|iot\b|edge device",
    "edge_ai": r"edge ai|on-device|edge inference|tinyml",
    "sensors": r"sensor|lidar|radar|imaging|camera|tactile",
    "ml_research": r"research lab|ai lab|frontier|reinforcement learning|neolab|researchers from|former (openai|deepmind|anthropic)",
    "foundation_models": r"foundation model|large language model|llm|pretrain|frontier model",
    "ai_infra": r"inference|gpu|training cluster|compute|ai infrastructure|model serving|eval",
    "space": r"satellite|space|orbit|launch vehicle|lunar",
    "energy": r"fusion|nuclear|solar|grid|energy storage|geothermal",
    "biotech": r"biotech|therapeut|drug|genom|protein",
    "medtech": r"medical device|surgical|medtech|diagnostic",
    "fintech": r"fintech|payments|banking|lending|insur",
}
FOCUS_WEIGHT = {"robotics": 1.0, "humanoids": 1.0, "physical_ai": 1.0, "embedded": 0.9, "semiconductors": 0.85,
                "hardware": 0.75, "edge_ai": 0.85, "sensors": 0.8, "drones": 0.85, "autonomy": 0.85,
                "ml_research": 0.85, "foundation_models": 0.7, "ai_infra": 0.55, "defense": 0.5, "space": 0.5}
_SECTOR_RE = {k: re.compile(v, re.I) for k, v in SECTOR_TERMS.items()}


def keyword_sectors(text):
    return [k for k, rx in _SECTOR_RE.items() if rx.search(text or "")]


def keyword_focus(sectors):
    return max([FOCUS_WEIGHT.get(s, 0.0) for s in sectors] or [0.0])
