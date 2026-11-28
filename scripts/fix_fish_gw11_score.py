"""
One-off (2026-11-28): league rule change -- a lineup that's SHORT a starter
no longer forfeits the gameweek; the empty slot just scores 0. Only a lineup
with TOO MANY starters in a position still scores 0 (see
check_position_counts / finalize_gw_results in app.py).

The only team ever zeroed under the old rule was Fish (manager 4) in GW11:
3 MIDs after moving Szoboszlai to FW, nothing over. This restores the score
he'd have had at close (78.25, recorded in the audit log when the penalty
was applied) and re-decides that one matchup's win/loss/tie. The opponent's
stored score is left exactly as it is; no other matchup is touched.

Report only by default; --apply writes. Run from scripts/ in Render Shell:
    python3 fix_fish_gw11_score.py
    python3 fix_fish_gw11_score.py --apply
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as A  # noqa: E402

MANAGER_ID, GW, SEASON = 4, 11, '2026-27'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()
    conn = A.get_db()

    pc = A.check_position_counts(conn, MANAGER_ID, GW)
    print("GW11 starters:", ', '.join(f"{p} {i['count']}/{i['target']}" for p, i in pc['positions'].items()))
    if pc['over']:
        print("Lineup has too many starters somewhere -- the penalty still applies. Nothing to do.")
        return 1

    pen = conn.execute("""SELECT detail_json FROM audit_log WHERE manager_id=? AND action='invalid_lineup_penalty'
                          AND detail_json LIKE '%"gw_number": 11%' ORDER BY id DESC LIMIT 1""",
                       (MANAGER_ID,)).fetchone()
    if not pen:
        print("No GW11 lineup penalty found for Fish in the audit log -- nothing to undo.")
        return 1
    score = round(json.loads(pen['detail_json'])['raw_score'], 2)
    now, _ = A.calc_team_score_for_gw(conn, MANAGER_ID, GW, season=SEASON)
    print(f"Score at close (from the penalty record): {score}  |  recalculated today: {round(now, 2)}")

    gw_id = conn.execute("SELECT id FROM gameweeks WHERE season=? AND gw_number=?", (SEASON, GW)).fetchone()['id']
    mine = conn.execute("SELECT * FROM results WHERE gw_id=? AND manager_id=?", (gw_id, MANAGER_ID)).fetchone()
    if not mine:
        print("No GW11 result row for Fish -- has GW11 been closed?")
        return 1
    if mine['fantasy_score'] != 0:
        print(f"Fish's GW11 score is already {mine['fantasy_score']} (not 0) -- looks already fixed.")
        return 0
    mu = conn.execute("SELECT * FROM matchups WHERE id=?", (mine['matchup_id'],)).fetchone()
    opp_id = mu['team_b_id'] if mu['team_a_id'] == MANAGER_ID else mu['team_a_id']
    opp = conn.execute("SELECT * FROM results WHERE gw_id=? AND manager_id=?", (gw_id, opp_id)).fetchone()
    names = {r['id']: r['name'] for r in conn.execute("SELECT id, name FROM managers")}

    def wlt(a, b):
        return (1, 0, 0) if a > b else (0, 1, 0) if a < b else (0, 0, 1)
    label = {(1, 0, 0): 'W', (0, 1, 0): 'L', (0, 0, 1): 'T'}
    new_me, new_opp = wlt(score, opp['fantasy_score']), wlt(opp['fantasy_score'], score)
    old_me = (mine['win'], mine['loss'], mine['tie'])
    old_opp = (opp['win'], opp['loss'], opp['tie'])
    print(f"\nGW11 matchup, Fish vs {names[opp_id]}:")
    print(f"  before: Fish 0.0 ({label[old_me]})  -  {names[opp_id]} {opp['fantasy_score']} ({label[old_opp]})")
    print(f"  after:  Fish {score} ({label[new_me]})  -  {names[opp_id]} {opp['fantasy_score']} ({label[new_opp]})")

    if not args.apply:
        print("\nDry run -- nothing written. Re-run with --apply to write.")
        return 0
    try:
        conn.execute("UPDATE results SET fantasy_score=?, win=?, loss=?, tie=? WHERE id=?",
                     (score, *new_me, mine['id']))
        conn.execute("UPDATE results SET win=?, loss=?, tie=? WHERE id=?", (*new_opp, opp['id']))
        A.log_audit(conn, None, 'scoring', 'lineup_penalty_reversed',
                    f"GW{GW}: Fish's 0 for a short lineup reversed under the new rule (short = empty slot "
                    f"scores 0, only too many starters forfeits) — score restored to {score}; "
                    f"vs {names[opp_id]} now {label[new_me]}",
                    {"gw_number": GW, "season": SEASON, "score": score, "opponent_id": opp_id,
                     "before": {"me": old_me, "opp": old_opp}, "after": {"me": new_me, "opp": new_opp}})
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"FAILED, rolled back, nothing written: {e}")
        return 1
    print("\nApplied. Standings read from these results, so they update straight away.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
