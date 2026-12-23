"""Offline tests for the confirmed-lineup sync (no network, throwaway DB).
Run from the repo root: venv/bin/python3 scripts/debugging/test_lineup_sync.py"""
import os
import sqlite3
import sys
import unittest
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
import app

SEASON = app.DRAFT_SEASON
FILLER = [f"Filler{chr(97 + i)} Person{chr(97 + i)}" for i in range(11)]


def make_db(players, rostered, minutes_to_kickoff=30):
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE players (id INTEGER PRIMARY KEY, name TEXT, club TEXT);
        CREATE TABLE rosters (player_name TEXT, gw_start INT, gw_end INT);
        CREATE TABLE gameweeks (id INTEGER PRIMARY KEY, gw_number INT, season TEXT);
        CREATE TABLE fixtures (id INTEGER PRIMARY KEY, gw_id INT, season TEXT, fotmob_id INT, match_date TEXT,
            kickoff_time TEXT, home_club TEXT, away_club TEXT, goals_home INT);
        CREATE TABLE player_start_status (player_name TEXT, gw INT, season TEXT, status TEXT,
            updated_by INT, updated_at TEXT, UNIQUE(player_name, gw, season));
    """)
    conn.execute("INSERT INTO gameweeks VALUES (1, 17, ?)", (SEASON,))
    ko = app.now_eastern_naive() + timedelta(minutes=minutes_to_kickoff)
    conn.execute("INSERT INTO fixtures VALUES (1, 1, ?, 99, ?, ?, 'Arsenal', 'Hull', NULL)",
                 (SEASON, ko.strftime('%Y-%m-%d'), ko.strftime('%H:%M')))
    conn.executemany("INSERT INTO players (name, club) VALUES (?, ?)", players)
    conn.executemany("INSERT INTO rosters VALUES (?, 1, NULL)", [(n,) for n in rostered])
    return conn


def page(kind, home, away):
    side = lambda names: {'starters': [{'name': n} for n in names]}
    return {'content': {'lineup': {'lineupType': kind, 'homeTeam': side(home), 'awayTeam': side(away)}}}


def run(conn, kind, home, away):
    with mock.patch.object(app, 'fotmob_page_data', return_value=page(kind, home, away)) as fetch:
        result = app.sync_confirmed_lineups(conn)
    status = {r['player_name']: r['status'] for r in conn.execute("SELECT * FROM player_start_status")}
    return result, status, fetch


class LineupSync(unittest.TestCase):
    def test_marks_variants_absentees_and_unclear(self):
        players = [("Oliver McBurnie", "Hull"), ("John Egan", "Hull"), ("Regan Slater", "Hull"),
                   ("Gabriel Magalhães", "Arsenal"), ("Gabriel Jesus", "Arsenal"), ("Martin Odegaard", "Arsenal"),
                   ("Louie Egan", "Hull")]
        conn = make_db(players, [p[0] for p in players])
        result, status, fetch = run(conn, 'standard', ["Gabriel", "Martin Ødegaard"] + FILLER[:9],
                                    ["Oli McBurnie", "John Egan"] + FILLER[:9])
        self.assertEqual(status, {"Oliver McBurnie": "starting", "John Egan": "starting",
                                  "Gabriel Magalhães": "starting", "Martin Odegaard": "starting",
                                  "Regan Slater": "not_starting"})
        self.assertEqual(result['unmatched'], ["GW17: Gabriel Jesus", "GW17: Louie Egan"])
        self.assertTrue(fetch.call_args.kwargs['fresh'])

    def test_only_standard_counts(self):
        for kind in ('predicted', 'lastStarting11', 'unavailable', None, 'somethingNew'):
            conn = make_db([("John Egan", "Hull")], ["John Egan"])
            result, status, _ = run(conn, kind, FILLER, ["John Egan"] + FILLER[:10])
            self.assertEqual((result['confirmed'], status), (0, {}), kind)

    def test_ambiguous_variant_left_alone(self):
        self.assertEqual(app._match_starters('Hull', ["J. Murphy"], ["Jacob Murphy", "Jamie Murphy"]), set())
        self.assertEqual(app._match_starters('Hull', ["Jac Murphy"], ["Jacob Murphy", "Jacqui Murphy"]), set())
        self.assertEqual(app._match_starters('Hull', ["Josh Hill"], ["James Hill"]), set())

    def test_near_miss_spelling_is_not_benched(self):
        self.assertFalse(app._confidently_absent("Tymur Tutierov", ["Timur Tuterov"]))
        self.assertTrue(app._confidently_absent("Regan Slater", ["John Egan", "Matt Crooks"]))

    def test_manager_mark_not_overwritten_with_not_starting(self):
        conn = make_db([("John Egan", "Hull")], ["John Egan"])
        conn.execute("INSERT INTO player_start_status VALUES ('John Egan', 17, ?, 'starting', 3, '')", (SEASON,))
        _, status, _ = run(conn, 'standard', FILLER, FILLER)
        self.assertEqual(status, {"John Egan": "starting"})

    def test_fresh_url_differs(self):
        urls = []
        def fake(req, timeout):
            urls.append(req.full_url)
            raise OSError
        with mock.patch.object(app.urllib.request, 'urlopen', fake):
            for fresh in (True, False):
                with self.assertRaises(OSError):
                    app.fotmob_page_data('/match/1', fresh=fresh)
        self.assertRegex(urls[0], r'/match/1\?t=\d+$')
        self.assertTrue(urls[1].endswith('/match/1'))


if __name__ == '__main__':
    unittest.main()
