"""
Rename a player to WhoScored's current spelling everywhere -- the players
row, rosters, projections, waivers, transactions, AND raw_stats -- so stats
stored under the old and new spellings join back up into one player.

Use it for the upload warning "that ID belongs to '<old>' -- names differ,
not renaming automatically" (auto-add only renames by itself when the
difference is accents alone). Standing rule: names follow WhoScored.

The WhoScored ID from the warning is required and must match the existing
row's ID, so this can't merge two different players by mistake.

Report only by default; --apply writes in one transaction. From scripts/:
    python3 rename_player.py "Macauley Zepa" "Macaulay Zepa" 642232
    python3 rename_player.py "Macauley Zepa" "Macaulay Zepa" 642232 --apply
"""
import argparse
import sqlite3
import sys

from init_db import DB_PATH
import player_sync


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('old', help='current (old) spelling in the players table')
    ap.add_argument('new', help="WhoScored's current spelling")
    ap.add_argument('whoscored_id', type=int, help='the WhoScored ID from the warning')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--db', default=DB_PATH, help=argparse.SUPPRESS)  # for testing
    args = ap.parse_args()
    old, new = args.old, args.new
    conn = sqlite3.connect(args.db)

    row = conn.execute("SELECT id, club, position, whoscored_id FROM players WHERE name=?", (old,)).fetchone()
    problems = []
    if not row:
        problems.append(f"no players row named {old!r}")
    elif row[3] != args.whoscored_id:
        problems.append(f"{old!r} has WhoScored ID {row[3]}, not {args.whoscored_id} -- not the same player?")
    if conn.execute("SELECT 1 FROM players WHERE name=?", (new,)).fetchone():
        problems.append(f"{new!r} already has its own players row -- needs a full merge, not a rename")

    counts = {}
    for table, col in player_sync._name_columns(conn):
        n = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (old,)).fetchone()[0]
        if n:
            counts[f"{table}.{col}"] = n
    already = conn.execute("SELECT COUNT(*) FROM raw_stats WHERE player_name=?", (new,)).fetchone()[0]

    if row:
        print(f"{old!r} -> {new!r}  ({row[1]} / {row[2]}, WhoScored {row[3]})")
    print("Rows under the old spelling that will be renamed:")
    for k, n in counts.items():
        print(f"  {k}: {n}")
    print(f"raw_stats rows already under the new spelling (joined up by this): {already}")
    if problems:
        print("\nNot safe, nothing written:")
        for p in problems:
            print(f"  - {p}")
        return 1
    if not args.apply:
        print("\nDry run -- nothing written. Re-run with --apply to write.")
        return 0
    try:
        player_sync._rename_everywhere(conn, old, new)
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"FAILED, rolled back, nothing written: {e}")
        return 1
    print(f"\nApplied: {old!r} is now {new!r} everywhere.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
