"""
One-off (2026-11-29): GW12 matches uploaded on 2026-11-28 while WhoScored was
refusing the Offensive/Defensive/Passing stats tabs, so only Summary-tab
stats went in. This fills in the seven stats that come only from those tabs,
transcribed by hand from screenshots of WhoScored's own tables:

    dribbles (Offensive: Dribbles)
    tackles, interceptions, clearances, blocked_shots (Defensive)
    acc_crosses, acc_long_balls (Passing: AccCrosses, AccLB)

Everything else (goals, assists, shots on target, key passes, cards, minutes,
saves) already came in with the scrape and isn't touched. Players not listed
had 0 in all seven.

Safety: only fills a row whose seven stats are still all 0 (i.e. still
summary-only); a row that already has any of them is reported and left
alone, so a later proper --rescrape is never overwritten. Every listed name
must match exactly one raw_stats row in that match or nothing is written.

Report only by default; --apply writes in one transaction. Run from scripts/:
    python3 fix_gw12_tab_stats.py
    python3 fix_gw12_tab_stats.py --apply
"""
import argparse
import sqlite3
import sys
import unicodedata

from init_db import DB_PATH

COLS = ('dribbles', 'tackles', 'interceptions', 'clearances', 'blocked_shots',
        'acc_crosses', 'acc_long_balls')

# match_id -> club -> player -> (drb, tkl, int, clr, blk, acc_crosses, acc_long_balls)
DATA = {
    1983831: {  # Manchester United 0-4 Brentford
        'Manchester United': {
            'Senne Lammens':      (0, 0, 0, 0, 0, 0, 8),
            'Diogo Dalot':        (0, 3, 2, 2, 0, 2, 1),
            'Leny Yoro':          (1, 3, 1, 3, 1, 0, 1),
            'Harry Maguire':      (0, 0, 1, 4, 1, 0, 2),
            'Lisandro Martínez':  (0, 1, 1, 2, 1, 0, 0),
            'Youri Tielemans':    (1, 1, 0, 1, 0, 0, 1),
            'Kobbie Mainoo':      (0, 1, 2, 0, 0, 0, 2),
            'Amad Diallo':        (0, 2, 0, 0, 0, 2, 0),
            'Bruno Fernandes':    (0, 1, 1, 0, 0, 0, 2),
            'Patrick Dorgu':      (0, 0, 0, 1, 0, 0, 0),
            'Joshua Zirkzee':     (2, 0, 2, 0, 1, 0, 0),
            'Matheus Cunha':      (0, 0, 1, 0, 0, 0, 1),
            'Bryan Mbeumo':       (0, 1, 0, 0, 0, 2, 0),
            'Luke Shaw':          (0, 1, 0, 2, 0, 0, 0),
        },
        'Brentford': {
            'Caoimhín Kelleher':  (0, 0, 0, 0, 0, 0, 8),
            'Michael Kayode':     (0, 0, 1, 2, 2, 0, 1),
            'Kristoffer Ajer':    (1, 1, 3, 4, 1, 0, 0),
            'Sepp van den Berg':  (0, 2, 3, 3, 3, 0, 0),
            'Keane Lewis-Potter': (0, 1, 2, 1, 1, 0, 1),
            'Vitaly Janelt':      (0, 0, 1, 2, 1, 2, 2),
            'Mamadou Sangaré':    (1, 2, 2, 0, 1, 0, 1),
            'Dango Ouattara':     (3, 2, 0, 2, 0, 1, 0),
            'Mikkel Damsgaard':   (0, 2, 2, 0, 1, 1, 3),
            'Jaidon Anthony':     (1, 0, 1, 1, 0, 0, 0),
            'Callum Wilson':      (0, 0, 1, 0, 0, 0, 0),
            'Mathias Jensen':     (0, 0, 0, 0, 0, 0, 1),
            'Fábio Carvalho':     (0, 1, 0, 0, 0, 0, 0),
        },
    },
    1983833: {  # Nottingham Forest 3-2 Chelsea
        'Nottingham Forest': {
            'Matz Sels':          (0, 0, 0, 1, 0, 0, 9),
            'Nikola Milenkovic':  (0, 0, 0, 9, 0, 0, 2),
            'Jair Cunha':         (1, 4, 0, 3, 1, 0, 6),
            'Murillo':            (0, 2, 1, 6, 1, 0, 4),
            'Daniel Muñoz':       (0, 1, 0, 1, 0, 1, 0),
            'Neco Williams':      (0, 2, 0, 4, 0, 0, 0),
            'Xaver Schlager':     (0, 2, 0, 0, 0, 0, 0),
            'James McAtee':       (1, 6, 0, 0, 0, 0, 3),
            'Morgan Gibbs-White': (0, 0, 1, 1, 0, 0, 2),
            'Igor Jesus':         (1, 2, 0, 3, 0, 0, 1),
            'Liam Delap':         (2, 2, 0, 0, 0, 0, 0),
            'Chris Wood':         (0, 0, 0, 1, 0, 0, 0),
            'Ibrahim Sangaré':    (0, 0, 0, 1, 0, 0, 0),
            'Dan Ndoye':          (0, 0, 1, 2, 1, 0, 0),
        },
        'Chelsea': {
            'Emiliano Martínez':  (0, 0, 0, 1, 0, 0, 6),
            'Josh Acheampong':    (3, 3, 2, 2, 1, 0, 0),
            'Wesley Fofana':      (0, 1, 1, 2, 0, 0, 1),
            'Moisés Caicedo':     (0, 4, 3, 1, 0, 0, 6),
            'Pep Chavarría':      (0, 2, 1, 2, 0, 0, 3),
            'Jordan Henderson':   (0, 1, 0, 2, 0, 2, 0),
            'Roméo Lavia':        (0, 2, 3, 0, 1, 0, 1),
            'Pedro Neto':         (6, 1, 0, 0, 0, 2, 3),
            'Cole Palmer':        (2, 0, 0, 1, 0, 0, 1),
            'Morgan Rogers':      (0, 0, 1, 0, 0, 0, 1),
            'Danny Welbeck':      (1, 0, 0, 0, 0, 0, 0),
            'Levi Colwill':       (0, 1, 0, 1, 0, 0, 2),
            'Marco Palestra':     (0, 0, 0, 0, 0, 0, 1),
        },
    },
    1983830: {  # Leeds 3-0 Coventry
        'Leeds': {
            'James Trafford':        (0, 0, 0, 1, 0, 0, 3),
            'Nico Elvedi':           (0, 1, 1, 17, 1, 0, 0),
            'James Justin':          (1, 2, 0, 1, 0, 0, 2),
            'Tarik Muharemovic':     (0, 1, 2, 14, 0, 0, 2),
            'Jayden Bogle':          (2, 2, 0, 1, 0, 0, 1),
            'Gabriel Gudmundsson':   (2, 1, 0, 1, 0, 0, 0),
            'Ethan Ampadu':          (0, 0, 2, 2, 0, 0, 2),
            'Ao Tanaka':             (2, 2, 0, 1, 1, 0, 1),
            'Sean Longstaff':        (0, 4, 0, 1, 0, 2, 1),
            'Noah Okafor':           (2, 1, 0, 0, 0, 1, 1),
            'Dominic Calvert-Lewin': (1, 0, 0, 1, 0, 0, 0),
            'Harry Wilson':          (0, 1, 0, 0, 0, 1, 0),
            'Lukas Nmecha':          (1, 0, 0, 0, 0, 0, 0),
            'Melvin Bard':           (0, 1, 1, 0, 1, 0, 0),
            'Anton Stach':           (0, 2, 0, 2, 0, 1, 0),
        },
        'Coventry': {
            'Carl Rushworth':     (0, 0, 0, 2, 0, 0, 6),
            'Ethan Pinnock':      (0, 1, 1, 6, 0, 0, 0),
            'Bobby Thomas':       (2, 1, 1, 5, 1, 0, 2),
            'Stephen Mfuni':      (2, 3, 0, 5, 2, 0, 2),
            'Milan van Ewijk':    (0, 4, 1, 1, 0, 0, 3),
            'Jay Dasilva':        (1, 2, 2, 5, 0, 0, 0),
            'Gustavo Hamer':      (0, 2, 0, 0, 0, 0, 8),
            'Frank Onyeka':       (0, 2, 1, 3, 1, 0, 1),
            'Jack Rudoni':        (2, 0, 0, 2, 0, 0, 2),
            'Tatsuhiro Sakamoto': (0, 2, 1, 0, 1, 0, 1),
            'Sidiki Cherif':      (0, 0, 0, 0, 1, 0, 0),
            'Matt Grimes':        (0, 0, 0, 0, 0, 1, 1),
            'Yann Gboho':         (4, 1, 0, 0, 0, 0, 0),
            'Ellis Simms':        (0, 0, 0, 1, 0, 0, 0),
        },
    },
    # Not uploaded as of 2026-11-29. If tomorrow's scrape brings it in with
    # every tab, these rows are left alone (they'll already have tab stats).
    1983829: {  # Ipswich 2-2 Aston Villa
        'Ipswich': {
            'Christian Walton':   (0, 0, 0, 1, 0, 0, 13),
            'Abdoul Ouattara':    (0, 1, 2, 0, 0, 0, 1),
            'Issa Diop':          (0, 2, 2, 5, 0, 0, 1),
            "Dara O'Shea":        (0, 0, 3, 6, 2, 0, 2),
            'Leif Davis':         (0, 4, 1, 3, 2, 1, 4),
            'Sasa Lukic':         (0, 3, 0, 0, 1, 0, 4),
            'Exequiel Palacios':  (1, 1, 3, 0, 0, 0, 0),
            'Abdul Fatawu':       (3, 3, 0, 1, 0, 2, 1),
            'Julio Enciso':       (3, 0, 1, 0, 0, 1, 1),
            'Jack Clarke':        (0, 2, 1, 0, 0, 0, 0),
            'Emersonn':           (0, 3, 0, 0, 0, 0, 0),
            'Florentino':         (0, 2, 1, 1, 1, 0, 1),
            'Jaden Philogene':    (2, 1, 0, 1, 0, 0, 0),
        },
        'Aston Villa': {
            'Zion Suzuki':           (0, 0, 0, 0, 0, 0, 7),
            'Taylor Harwood-Bellis': (0, 1, 0, 1, 0, 0, 3),
            'Victor Lindelöf':       (0, 0, 0, 9, 3, 0, 5),
            'Pau Torres':            (0, 0, 0, 4, 0, 0, 2),
            'Ian Maatsen':           (0, 7, 1, 1, 0, 1, 0),
            'Boubacar Kamara':       (1, 3, 1, 5, 0, 0, 4),
            'João Gomes':            (0, 4, 0, 1, 0, 0, 0),
            'Alysson':               (2, 1, 0, 0, 0, 0, 0),
            'John McGinn':           (0, 1, 0, 0, 0, 6, 0),
            'Johan Manzambi':        (4, 7, 0, 1, 0, 0, 0),
            'Nicolas Jackson':       (4, 1, 0, 1, 0, 0, 0),
            'Ross Barkley':          (0, 0, 0, 1, 0, 0, 0),
            'Leon Goretzka':         (0, 0, 0, 0, 0, 0, 1),
            'Matty Cash':            (0, 1, 0, 1, 0, 0, 0),
            'Ibrahim Mbaye':         (2, 0, 0, 0, 0, 0, 0),
        },
    },
}


def norm(s):
    d = unicodedata.normalize('NFKD', s or '')
    return ''.join(c for c in d if not unicodedata.combining(c)).lower().strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--db', default=DB_PATH, help=argparse.SUPPRESS)  # for testing
    args = ap.parse_args()
    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row

    updates, problems, skipped = [], [], []
    for match_id, clubs in DATA.items():
        rows = conn.execute(f"SELECT id, player_name, club, {', '.join(COLS)} FROM raw_stats "
                            f"WHERE match_id=? AND external=0", (match_id,)).fetchall()
        if not rows:
            skipped.append(f"match {match_id}: not uploaded yet -- nothing to fill")
            continue
        for club, players in clubs.items():
            pool = [r for r in rows if r['club'] == club]
            if not pool:
                problems.append(f"match {match_id}: no rows for club {club!r} (clubs here: "
                                f"{sorted({r['club'] for r in rows})})")
                continue
            for name, vals in players.items():
                hits = [r for r in pool if r['player_name'] == name] or \
                       [r for r in pool if norm(r['player_name']) == norm(name)] or \
                       [r for r in pool if norm(r['player_name']).startswith(norm(name))]
                if len(hits) != 1:
                    problems.append(f"match {match_id} {club}: {name!r} matched {len(hits)} rows "
                                    f"{[h['player_name'] for h in hits]}")
                    continue
                r = hits[0]
                cur = tuple(r[c] or 0 for c in COLS)
                if cur == tuple(vals):
                    skipped.append(f"{r['player_name']}: already correct")
                elif any(cur):
                    skipped.append(f"{r['player_name']}: already has tab stats {dict(zip(COLS, cur))} "
                                   f"-- left alone (rescraped?)")
                else:
                    updates.append((r['id'], r['player_name'], match_id, vals))

    for _, name, match_id, vals in updates:
        print(f"  {match_id}  {name:24} " + '  '.join(f"{c}={v}" for c, v in zip(COLS, vals) if v))
    print(f"\n{len(updates)} row(s) to fill, {len(skipped)} skipped.")
    for s in skipped:
        print(f"  skip: {s}")
    if problems:
        print("\nProblems -- nothing will be written until these are fixed:")
        for p in problems:
            print(f"  - {p}")
        return 1
    if not args.apply:
        print("\nDry run -- nothing written. Re-run with --apply to write.")
        return 0
    try:
        for row_id, _, _, vals in updates:
            conn.execute(f"UPDATE raw_stats SET {', '.join(c + '=?' for c in COLS)} WHERE id=?",
                         (*vals, row_id))
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"FAILED, rolled back, nothing written: {e}")
        return 1
    print("\nApplied. GW12 scores recalculate from these straight away (the week isn't closed).")
    return 0


if __name__ == '__main__':
    sys.exit(main())
