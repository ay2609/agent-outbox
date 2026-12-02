# Funding Radar

Tracks startups that just received money (pre-seed through Series B and beyond), with a focus score for robotics,
hardware, embedded, chips, sensors, drones, autonomy and ML-research labs. Runs on your Mac mini, viewable over Tailscale.

## Install (once)

```bash
cd funding-tracker
./install.sh
```

Needs: macOS `python3` (3.9+, no packages), the `claude` CLI logged in to your Claude plan, Tailscale (optional; without it
the dashboard listens on your LAN at port 8787).

## What runs

| Job | When | What | Usage |
| --- | --- | --- | --- |
| ingest | every 3 h | SEC Form D, 13 RSS feeds, 19 Google News searches, Hacker News, YC directory → Claude **Sonnet** classifies in batches of 25 | Claude plan |
| sweep | 08:13, 18:13 | 5 Claude **Sonnet** research agents search the web for rounds the feeds missed | Claude plan |
| refine | 02:37 | Claude **Opus** agent verifies/fills website, description, investors, dates on up to 30 focus rounds | Claude plan |
| dashboard | always | `http://127.0.0.1:8787`, published to your tailnet via `tailscale serve` | — |

Claude calls use `claude -p` (headless Claude Code), so they draw on your plan's usage limit, not an API key.
`ANTHROPIC_API_KEY` is removed from the environment for these calls unless you set `"force_subscription": false`.

## Commands

```bash
python3 -m tracker run --days 2          # what the scheduler runs
python3 -m tracker run --only edgar,rss  # subset of sources
python3 -m tracker sweep --days 3        # agent sweep now
python3 -m tracker refine --limit 50     # opus refine now
python3 -m tracker import-seed seed/     # load research JSON
python3 -m tracker stats
tail -f logs/com.fundingradar.ingest.log
```

## Tuning

- `config/config.json`: feeds, Google News queries, models (`classify_model`, `sweep_model`, `refine_model`), sources on/off.
- `config/config.local.json`: machine overrides (written by install.sh), e.g. `{"use_claude": false}`.
- Set `TRACKER_USER_AGENT="Your Name you@example.com"` in the plists if SEC asks for contact info (fair-access policy).
- Focus view = `focus >= 0.6`; scores come from Claude, or keywords when Claude is unavailable.

## Data

`data/tracker.db` (SQLite): `raw_items` (everything fetched), `companies`, `rounds` (merged: same company within 60 days
= one round, sources accumulate), `runs` (per-source health shown on the dashboard).
