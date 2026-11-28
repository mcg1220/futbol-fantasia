"""
One-off (2026-11-29): Ipswich 2-2 Aston Villa (GW12, match 1983829) couldn't
be scraped -- WhoScored/Cloudflare blocked every stats tab that weekend -- so
this builds the match from screenshots of WhoScored's own tables and match
centre, and saves it through scraper.save_to_db (the same path an upload
takes, including player_sync).

Sources: Summary tab (shots on target, key passes), key-event icons (goals,
assists, yellows, last-man tackle, MOTM star), sub arrows (minutes), the
match-centre saves box (Walton 6, Suzuki 3), and the Offensive/Defensive/
Passing tab stats already transcribed in fix_gw12_tab_stats.DATA.
Minutes follow the scraper's rules: subbed off at m -> m, subbed on at
m -> 90-m, unused sub -> 0. Not visible in the screenshots and so left at 0:
goal-line clearances, errors leading to goals, own goals, penalty saves.

A later complete scrape with --rescrape replaces all of this.

Report only by default; --apply writes. Refuses if the match already has
rows. Run from scripts/ in Render Shell:
    python3 add_gw12_ipswich_villa.py
    python3 add_gw12_ipswich_villa.py --apply
"""
import argparse
import sqlite3
import sys

import scraper
from fix_gw12_tab_stats import DATA, COLS
from init_db import DB_PATH

MATCH_ID, GW, HOME, AWAY, GOALS_HOME, GOALS_AWAY = 1983829, 12, 'Ipswich', 'Aston Villa', 2, 2
TAB_NAME = {'Abdul Fatawu': 'Abdul Fatawu Issahaku'}  # short key used in fix_gw12_tab_stats

# name: (lineup position or 'Sub', shots_on_target, key_passes, extras)
# extras: goals, assists, yellow_cards, lmt, motm, saves, off=<min>, on=<min>
LINEUPS = {
    'Ipswich': {
        'Christian Walton':      ('GK', 0, 0, dict(saves=6)),
        'Abdoul Ouattara':       ('DR', 0, 0, {}),
        'Issa Diop':             ('DC', 0, 0, {}),
        "Dara O'Shea":           ('DC', 0, 0, {}),
        'Leif Davis':            ('DL', 1, 1, dict(goals=1, lmt=1)),
        'Sasa Lukic':            ('DMC', 0, 1, dict(yellow_cards=1)),
        'Exequiel Palacios':     ('DMC', 0, 0, dict(off=67)),
        'Abdul Fatawu Issahaku': ('AMR', 0, 1, {}),
        'Julio Enciso':          ('AMC', 3, 1, dict(assists=1)),
        'Jack Clarke':           ('AML', 0, 3, dict(off=73)),
        'Emersonn':              ('FW', 1, 0, dict(goals=1, yellow_cards=1, off=73)),
        'Zian Flemming':         ('Sub', 0, 0, dict(on=73)),
        'Florentino':            ('Sub', 0, 1, dict(on=67)),
        'Jaden Philogene':       ('Sub', 0, 0, dict(on=73)),
        'Chuba Akpom':           ('Sub', 0, 0, {}),
        'Darnell Furlong':       ('Sub', 0, 0, {}),
        'Azor Matusiwa':         ('Sub', 0, 0, {}),
        'Kjell Scherpen':        ('Sub', 0, 0, {}),
        'Daizen Maeda':          ('Sub', 0, 0, {}),
        'Jacob Greaves':         ('Sub', 0, 0, {}),
    },
    'Aston Villa': {
        'Zion Suzuki':           ('GK', 0, 0, dict(saves=3)),
        'Taylor Harwood-Bellis': ('DR', 0, 1, dict(off=67)),
        'Victor Lindelöf':       ('DC', 0, 0, {}),
        'Pau Torres':            ('DC', 2, 1, dict(assists=1)),
        'Ian Maatsen':           ('DL', 0, 3, {}),
        'Boubacar Kamara':       ('DMC', 0, 1, dict(yellow_cards=1)),
        'João Gomes':            ('DMC', 1, 1, dict(goals=1, yellow_cards=1, off=77)),
        'Alysson':               ('AMR', 1, 1, dict(goals=1, yellow_cards=1, off=67)),
        'John McGinn':           ('AMC', 1, 6, dict(yellow_cards=1, off=77)),
        'Johan Manzambi':        ('AML', 1, 2, dict(assists=1, motm=1)),
        'Nicolas Jackson':       ('FW', 2, 1, dict(off=82)),
        'Ross Barkley':          ('Sub', 0, 1, dict(on=77)),
        'Leon Goretzka':         ('Sub', 0, 0, dict(on=77)),
        'Matty Cash':            ('Sub', 0, 0, dict(yellow_cards=1, on=67)),
        'Ibrahim Mbaye':         ('Sub', 0, 1, dict(on=67)),
        'Brian Madjo':           ('Sub', 0, 0, dict(on=82)),
        'Marco Bizot':           ('Sub', 0, 0, {}),
        'Tyrone Mings':          ('Sub', 0, 0, {}),
        'Emiliano Buendía':      ('Sub', 0, 0, {}),
        'George Hemmings':       ('Sub', 0, 0, {}),
    },
}


def build():
    tabs = {TAB_NAME.get(n, n): v for club in DATA[MATCH_ID].values() for n, v in club.items()}
    out = []
    for club, players in LINEUPS.items():
        for name, (pos, sot, kp, ex) in players.items():
            p = scraper.empty_player(name, club)
            if pos != 'Sub':
                p['position'] = pos
            p['shots_on_target'], p['key_passes'] = sot, kp
            for k in ('goals', 'assists', 'yellow_cards', 'lmt', 'motm', 'saves'):
                p[k] = ex.get(k, 0)
            if 'off' in ex:
                p['sub_off_min'] = p['minutes_played'] = ex['off']
            if 'on' in ex:
                p['sub_on_min'] = ex['on']
                p['minutes_played'] = 90 - ex['on']
            if pos == 'Sub' and 'on' not in ex:
                p['minutes_played'] = 0
            for col, v in zip(COLS, tabs.pop(name, (0,) * len(COLS))):
                p[col] = v
            out.append(p)
    return out, tabs  # leftover tabs = names that didn't match a lineup entry


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()

    players, leftover = build()
    if leftover:
        print(f"Tab stats with no matching lineup name: {sorted(leftover)} -- fix before applying.")
        return 1
    goals = {c: sum(p['goals'] for p in players if p['club'] == c) for c in (HOME, AWAY)}
    if (goals[HOME], goals[AWAY]) != (GOALS_HOME, GOALS_AWAY):
        print(f"Goals don't add up to {GOALS_HOME}-{GOALS_AWAY}: {goals}")
        return 1

    show = ('minutes_played', 'goals', 'assists', 'shots_on_target', 'key_passes') + COLS + \
           ('saves', 'yellow_cards', 'lmt', 'motm')
    for p in players:
        if p['minutes_played']:
            print(f"  {p['club'][:7]:7} {p['player_name']:24} " +
                  '  '.join(f"{k}={p[k]}" for k in show if p[k]))
    unused = [p['player_name'] for p in players if not p['minutes_played']]
    print(f"\n{len(players)} players ({len(unused)} unused subs: {', '.join(unused)})")

    conn = sqlite3.connect(DB_PATH)
    existing = conn.execute("SELECT COUNT(*) FROM raw_stats WHERE match_id=?", (MATCH_ID,)).fetchone()[0]
    known = {r[0] for r in conn.execute("SELECT name FROM players")}
    conn.close()
    missing = [p['player_name'] for p in players if p['player_name'] not in known]
    if missing:
        print(f"Not in the player list (won't be pickable until added): {missing}")
    if existing:
        print(f"\nMatch {MATCH_ID} already has {existing} row(s) -- not writing. "
              f"(If that's a real scrape, it supersedes this.)")
        return 1
    if not args.apply:
        print("\nDry run -- nothing written. Re-run with --apply to write.")
        return 0
    scraper.save_to_db(players, MATCH_ID, GW, HOME, AWAY, GOALS_HOME, GOALS_AWAY)
    print("Applied. GW12 scores include this match straight away.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
