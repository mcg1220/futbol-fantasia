"""
One-off (2026-12-04): players subbed on in the 90th minute or later were
stored with 90-minus-sub-minute minutes: 0 at exactly 90' (scored no
appearance point) and negative in stoppage time (e.g. Ryan Yates, GW12,
on at 92' -> -2; scored correctly, displayed wrong). League rule: any sub
coming on at 90' or later gets 1 minute = the 1-point appearance. scraper.py
now does this going forward; this fixes rows already stored.

Closed gameweeks' matchup results are stored separately and are not
re-decided by this; only player points/totals shown on the site change.

Report only by default; --apply writes. Run from scripts/ in Render Shell:
    python3 fix_stoppage_time_subs.py
    python3 fix_stoppage_time_subs.py --apply
"""
import argparse
import sqlite3
import sys

from init_db import DB_PATH


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--db', default=DB_PATH, help=argparse.SUPPRESS)  # for testing
    args = ap.parse_args()
    conn = sqlite3.connect(args.db)
    rows = conn.execute("""SELECT id, player_name, club, gw_number, match_id, sub_on_min, minutes_played
                           FROM raw_stats WHERE sub_on_min >= 90 AND COALESCE(minutes_played, 0) != 1
                           ORDER BY gw_number, player_name""").fetchall()
    gained = 0
    for _, name, club, gw, mid, on, mins in rows:
        effect = "+1 point (had none)" if not mins else "display only (already scored 1)"
        gained += not mins
        print(f"  GW{gw:<3} {name:26} {club:18} on {on}'  minutes {mins} -> 1   {effect}")
    print(f"\n{len(rows)} row(s) to fix; {gained} of them gain the 1-point appearance.")
    if not args.apply or not rows:
        print("Dry run -- nothing written. Re-run with --apply to write." if rows else "Nothing to do.")
        return 0
    conn.execute("UPDATE raw_stats SET minutes_played=1 WHERE sub_on_min >= 90 AND COALESCE(minutes_played, 0) != 1")
    conn.commit()
    print("Applied.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
