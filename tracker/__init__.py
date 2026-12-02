"""Funding round tracker: ingest, classify, store, serve."""
import os
from pathlib import Path

ROOT = Path(os.environ.get("TRACKER_HOME", Path(__file__).resolve().parent.parent))
DATA = ROOT / "data"
CONFIG = ROOT / "config"
LOGS = ROOT / "logs"
DB_PATH = Path(os.environ.get("TRACKER_DB", DATA / "tracker.db"))

for _d in (DATA, LOGS):
    _d.mkdir(parents=True, exist_ok=True)
