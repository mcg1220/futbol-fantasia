"""
One-off (2026-12-04): players subbed on in the 90th minute or later were
stored with 90-minus-sub-minute minutes: 0 at exactly 90' (scored no
appearance point) and negative in stoppage time (e.g. Ryan Yates, GW12,
on at 92' -> -2; scored correctly, displayed wrong). League rule: any sub
coming on at 90' or later gets 1 minute = the 1-point appearance. scraper.py
now does this going forward; this fixes rows already stored.

raw_stats holds last season too (2025-26, match_id < 1983000). By default
only this season (2026-27) is touched; --all-seasons includes 2025-26.

For this season, a "+1 point" player who was in a manager's starting XI that
gameweek is flagged: closed gameweeks' head-to-head results are stored and
are NOT re-decided by this, so that team's shown score would rise by 1 while
its recorded W/L/T stays as it was.

Report only by default; --apply writes. Run from scripts/ in Render Shell:
    python3 fix_stoppage_time_subs.py
    python3 fix_stoppage_time_subs.py --apply
    python3 fix_stoppage_time_subs.py --all-seasons [--apply]
"""
import argparse
import sqlite3
import sys

from init_db import DB_PATH

SEASON_CUTOFF = 1983000  # keep in sync with app.py: match_ids below this are 2025-26


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--all-seasons', action='store_true', help='also fix 2025-26 rows')
    ap.add_argument('--db', default=DB_PATH, help=argparse.SUPPRESS)  # for testing
    args = ap.parse_args()
    conn = sqlite3.connect(args.db)

    where = "sub_on_min >= 90 AND COALESCE(minutes_played, 0) != 1"
    if not args.all_seasons:
        where += f" AND match_id >= {SEASON_CUTOFF}"
    rows = conn.execute(f"""SELECT id, player_name, club, gw_number, match_id, sub_on_min, minutes_played
                            FROM raw_stats WHERE {where}
                            ORDER BY match_id >= {SEASON_CUTOFF} DESC, gw_number, player_name""").fetchall()

    managers = {r[0]: r[1] for r in conn.execute("SELECT id, name FROM managers")}
    def starter_of(name, gw):
        r = conn.execute("""SELECT manager_id FROM rosters WHERE player_name=? AND slot_type='starter'
                            AND gw_start<=? AND (gw_end IS NULL OR gw_end>=?)""", (name, gw, gw)).fetchone()
        return managers.get(r[0], f"manager {r[0]}") if r else None

    gained, flagged = 0, []
    for _, name, club, gw, mid, on, mins in rows:
        season = '2026-27' if mid >= SEASON_CUTOFF else '2025-26'
        effect = "+1 point (had none)" if not mins else "display only (already scored 1)"
        note = ''
        if not mins:
            gained += 1
            if season == '2026-27':
                owner = starter_of(name, gw)
                if owner:
                    note = f"   <-- in {owner}'s starting XI"
                    flagged.append(f"GW{gw} {name} ({owner})")
        print(f"  {season} GW{gw:<3} {name:26} {club:18} on {on}'  minutes {mins} -> 1   {effect}{note}")

    scope = "all seasons" if args.all_seasons else "2026-27 only (add --all-seasons for 2025-26)"
    print(f"\n{len(rows)} row(s) to fix [{scope}]; {gained} gain the 1-point appearance.")
    if flagged:
        print("Started for a manager that week (their shown score rises by 1; stored W/L/T unchanged):")
        for f in flagged:
            print(f"  - {f}")
    else:
        print("None of the point-gaining players was in a manager's starting XI.")
    if not args.apply or not rows:
        print("Dry run -- nothing written. Re-run with --apply to write." if rows else "Nothing to do.")
        return 0
    conn.execute(f"UPDATE raw_stats SET minutes_played=1 WHERE {where}")
    conn.commit()
    print("Applied.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
