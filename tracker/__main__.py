"""CLI: python3 -m tracker <command>

  run [--days N] [--only edgar,rss,...]   fetch sources, classify, merge (the scheduled job)
  sweep [--days N]                         Claude web-research sweep only
  refine [--limit N]                       Claude (opus) fills gaps on high-focus rounds
  import-seed <folder>                     load research JSON files
  serve [--port 8787]                      dashboard (binds 0.0.0.0 so Tailscale peers can reach it)
  stats                                    counts per source/stage
"""
import argparse
import fcntl
import sys

from . import DATA, db
from .pipeline import fetch_all, import_seed, load_config, process


def _lock():
    fh = open(DATA / ".run.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another run is in progress; exiting")
        sys.exit(0)
    return fh


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tracker")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("--days", type=int, default=2)
    p.add_argument("--only", default=None)
    p.add_argument("--no-classify", action="store_true")
    p = sub.add_parser("sweep")
    p.add_argument("--days", type=int, default=2)
    p = sub.add_parser("refine")
    p.add_argument("--limit", type=int, default=30)
    p = sub.add_parser("import-seed")
    p.add_argument("folder")
    p = sub.add_parser("serve")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--host", default="0.0.0.0")
    p = sub.add_parser("apply-refine")
    p.add_argument("files", nargs="+")
    sub.add_parser("stats")
    a = ap.parse_args(argv)

    cfg = load_config()
    if a.cmd == "serve":
        from .server import serve
        serve(a.host, a.port)
        return
    con = db.connect()
    if a.cmd == "stats":
        for r in con.execute("SELECT source, status, COUNT(*) n FROM raw_items GROUP BY 1,2 ORDER BY 1,2"):
            print(f"{r['source']:<22} {r['status']:<11} {r['n']}")
        print("rounds:", con.execute("SELECT COUNT(*) FROM rounds").fetchone()[0])
        for r in con.execute("SELECT stage, COUNT(*) n FROM rounds GROUP BY 1 ORDER BY 2 DESC"):
            print(f"  {r['stage']:<14} {r['n']}")
        return
    lock = _lock()  # noqa: F841
    if a.cmd == "run":
        print(f"[{db.now_iso()}] run")
        fetch_all(con, cfg, since_days=a.days, only=a.only.split(",") if a.only else None)
        if not a.no_classify:
            print("  new/updated rounds:", process(con, cfg))
    elif a.cmd == "sweep":
        fetch_all(con, cfg, since_days=a.days, only=["agent_sweep"])
        print("  new/updated rounds:", process(con, cfg))
    elif a.cmd == "refine":
        from .agents import refine
        print("  refined:", refine(cfg, con, limit=a.limit))
    elif a.cmd == "apply-refine":
        import json
        from .agents import apply_refined
        for f in a.files:
            print(f"  {f}: updated", apply_refined(con, json.load(open(f))))
    elif a.cmd == "import-seed":
        print("  rounds created/merged:", import_seed(con, a.folder))


if __name__ == "__main__":
    main()
