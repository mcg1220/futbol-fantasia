"""
Scrape a single WhoScored match locally and upload the results straight
into the live site's database over the network -- a stopgap for whenever
the hosted scraper can't reach WhoScored itself (see diagnose_scrape.py:
WhoScored's Cloudflare protection currently hard-blocks Render's IP).

Uses plain playwright with a normal desktop user-agent, not scraper.py's
patchright setup -- proven to work reliably from a residential IP, unlike
patchright here (see the GW1 diagnostic history for why). Reuses all of
scraper.py's actual parsing logic (TABS, click_tab, scrape_team_tab,
scrape_saves, etc.), just not its browser-launch step.

You need your own manager login (same one you use on the site) -- nobody
needs Render access for this. The site's /api/scrape/upload endpoint
accepts any logged-in manager's submission and writes it through the same
save_to_db() path a normal server-side scrape would use. By default this
is idempotent -- safe to re-run, it skips players already saved for that
match -- which means re-running it will NOT fix a match that was scraped
too early (e.g. mid-match) and left incomplete/stale stats; pass
--rescrape to delete and replace that match's stats instead.

Usage:
    python3 scrape_and_upload.py --match_id 1983547 --gw 1 --manager_id 2
    python3 scrape_and_upload.py --match_id 1983547,1983548,1983549 --gw 1 --manager_id 2
    python3 scrape_and_upload.py --match_id 1983547 --gw 1 --manager_id 2 --site http://localhost:5050
    python3 scrape_and_upload.py --match_id 1983547 --gw 1 --manager_id 2 --rescrape

--match_id accepts a comma-separated list to do several matches in one
run (one login, one at a time). You'll be prompted for your PIN (not
passed on the command line, so it doesn't end up in shell history).

Pauses 10-20s between matches in a multi-match run -- hitting WhoScored
back-to-back with no delay looks bot-like and is the leading suspect for
a run that dies partway through with no Python error at all (a silent
kill, rather than a caught timeout). If a run still dies silently after
this change, that points back to something OS-level instead -- e.g. a
macOS Gatekeeper "Malicious Script Blocked" dialog killing the process,
fixed by running `xattr -cr ~/Library/Caches/ms-playwright && playwright
install --force` and re-running.
"""
import argparse
import getpass
import http.cookiejar
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request

import scraper
from playwright.sync_api import sync_playwright
from camoufox.sync_api import Camoufox
from camoufox import NewBrowser

DEFAULT_SITE = "https://futbol-fantasia.onrender.com"

# Pause between consecutive matches in a multi-match run -- hitting
# WhoScored back-to-back with zero delay looks more bot-like than a person
# actually reading each match's page, and is the leading suspect for scrapes
# that die partway through a long --match_id list with no Python error at
# all (a silent kill, rather than a caught timeout/exception).
DELAY_BETWEEN_MATCHES_SECONDS = (10, 20)


SITE_DOWN_RETRY_WAIT_SECONDS = 30


class WhoScoredDown(Exception):
    pass


def load_match_page(page, url, attempts=3, wait=SITE_DOWN_RETRY_WAIT_SECONDS):
    """goto, but treat WhoScored's own server errors (Cloudflare serving a
    "502: Bad gateway" page -- no exception, just the wrong page) as a
    failure worth retrying, and say so plainly instead of letting it surface
    later as a cryptic `.home .team-link` locator timeout."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
            status = resp.status if resp else None
            title = page.title()
            if (status is not None and status >= 500) or "bad gateway" in title.lower():
                last = f"HTTP {status} ({title})"
            else:
                return
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
        if attempt < attempts:
            print(f"    ⚠️  WhoScored isn't serving the page ({last}) -- attempt {attempt}/{attempts}, "
                  f"waiting {wait}s and retrying...")
            time.sleep(wait)
    raise WhoScoredDown(f"WhoScored is down or erroring ({last}) -- nothing wrong on our side, "
                        f"try this match again later")


# def scrape_saves_fresh(p, match_id, home_team, away_team, home_players, away_players):
def scrape_saves_fresh(browser, match_id, home_team, away_team, home_players, away_players):
    """Saves come from a second page (/live). Loading it in the same browser
    session that just went through the four stats tabs gets an empty page
    from WhoScored (seen 2026-11-28 with Playwright 1.65 / Chrome 159: the
    totalSaves box never renders), while a fresh browser gets it straight
    away -- the same reason the other WhoScored scripts use a fresh browser
    per page load."""
    
    # browser = p.chromium.launch(headless=True)
    # browser = NewBrowser(p, headless=True)
    try:
        page = browser.new_context(user_agent=UA).new_page()
        page.route("**/*.{png,jpg,jpeg,gif,woff,woff2}", lambda route: route.abort())
        return scraper.scrape_saves(page, match_id, home_team, away_team, home_players, away_players)
    finally:
        browser.close()


UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0.0.0 Safari/537.36")


def scrape_match_plain_playwright(match_id):
    """Same flow as scraper.py's scrape_match(), but with plain playwright
    + a custom desktop UA instead of scraper.py's current patchright setup."""
    home_players, away_players = {}, {}
    home_team = away_team = ""
    goals_home = goals_away = 0
    tab_failures = []
    url = scraper.build_match_url(match_id)
    print(f"Scraping: {url}")

    # with sync_playwright() as p:
        # browser = NewBrowser(p, headless=True)
        # browser = p.chromium.launch(headless=True)
    with Camoufox(headless=False) as browser:
        try:
            # context = browser.new_context(user_agent=UA)
            # page = context.new_page()
            # page.route("**/*.{png,jpg,jpeg,gif,woff,woff2}", lambda route: route.abort())
            page = browser.new_page()

            print("  Loading page...")
            load_match_page(page, url)
            time.sleep(5)

            scraper.accept_cookies(page)
            scraper.dismiss_overlays(page)

            home_team = page.locator(".home .team-link").first.inner_text(timeout=5000).strip()
            away_team = page.locator(".away .team-link").first.inner_text(timeout=5000).strip()
            print(f"  Teams: {home_team} vs {away_team}")

            score_text = page.locator(".result").first.inner_text(timeout=5000).strip()
            parts = re.split(r'[:\-]', score_text)
            goals_home = scraper.parse_int(parts[0])
            goals_away = scraper.parse_int(parts[1])
            print(f"  Score: {goals_home}-{goals_away}")

            for tab in scraper.TABS:
                print(f"  Scraping {tab} tab...")
                scraper.dismiss_overlays(page)

                home_container = f"statistics-table-home-{tab}"
                ok = scraper.click_tab(page, "home", tab, home_container)
                scraper.scrape_team_tab(page, home_container, home_team, home_players)
                if not ok:
                    tab_failures.append(f"home/{tab}")

                away_container = f"statistics-table-away-{tab}"
                ok = scraper.click_tab(page, "away", tab, away_container)
                scraper.scrape_team_tab(page, away_container, away_team, away_players)
                if not ok:
                    tab_failures.append(f"away/{tab}")

            print("  Scraping saves...")
            # Saves feed goalkeeper points. Uploading without them silently
            # under-scores both keepers, and a normal re-run won't repair it
            # (existing rows are skipped), so retry once and otherwise refuse.
            # if not scrape_saves_fresh(p, match_id, home_team, away_team, home_players, away_players):
            if not scrape_saves_fresh(browser, match_id, home_team, away_team, home_players, away_players):
                print(f"    ⚠️  Saves failed -- waiting {SITE_DOWN_RETRY_WAIT_SECONDS}s and trying once more...")
                time.sleep(SITE_DOWN_RETRY_WAIT_SECONDS)
                # if not scrape_saves_fresh(p, match_id, home_team, away_team, home_players, away_players):
                if not scrape_saves_fresh(browser, match_id, home_team, away_team, home_players, away_players):
                    raise Exception("could not get goalkeeper saves -- NOT uploading this match "
                                    "(partial data would under-score both keepers); re-run it later")
        finally:
            browser.close()

    all_players = list(home_players.values()) + list(away_players.values())
    print(f"  Scraped {len(home_players)} home, {len(away_players)} away players.")
    if tab_failures:
        # A missing tab means a whole stat category silently scores 0 for one
        # side -- never upload that (this is how GW12 went in summary-only).
        raise Exception(f"stats tab(s) didn't load: {', '.join(tab_failures)} -- NOT uploading this "
                        f"match (it would score those stats as 0); re-run it later")

    return all_players, home_team, away_team, goals_home, goals_away


def login(opener, site, manager_id, pin):
    req = urllib.request.Request(
        f"{site}/login", method="POST",
        data=json.dumps({"manager_id": manager_id, "pin": pin}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with opener.open(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"Login failed: {e.read().decode()}")
        sys.exit(1)


UPLOAD_PLAYER_FIELDS = set(scraper.empty_player("", "").keys()) | {"player_id", "position"}


def clean_players_for_upload(players):
    """Strip internal-only parsing state (e.g. parse_incidents' _seen_incidents
    set, not JSON-serializable and not a raw_stats column) down to just the
    fields the upload endpoint actually accepts."""
    return [{k: p[k] for k in UPLOAD_PLAYER_FIELDS if k in p} for p in players]


def upload(opener, site, match_id, gw, home_team, away_team, goals_home, goals_away, players, rescrape=False):
    players = clean_players_for_upload(players)
    payload = {
        "match_id": match_id, "gw": gw,
        "home_team": home_team, "away_team": away_team,
        "goals_home": goals_home, "goals_away": goals_away,
        "players": players, "rescrape": rescrape,
    }
    req = urllib.request.Request(
        f"{site}/api/scrape/upload", method="POST",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with opener.open(req, timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"Upload failed: {e.read().decode()}")
        sys.exit(1)


def report_player_sync(sync):
    """What the upload changed in the player list (see player_sync.py)."""
    for a in sync.get("added", []):
        print(f"  + New player added: {a['name']} ({a['club']}, {a['position'] or 'position pending'})")
    for r in sync.get("renamed", []):
        print(f"  ~ Renamed to WhoScored's new spelling: {r}")
    for n in sync.get("made_pickable", []):
        print(f"  ~ Now pickable: {n}")
    for c in sync.get("club_updated", []):
        print(f"  ~ Club updated: {c}")
    for c in sync.get("id_corrected", []):
        print(f"  ~ WhoScored ID corrected: {c}")
    for f in sync.get("flags", []):
        print(f"  ⚠️  Needs a look (left unchanged): {f}")


def send_profile_positions(opener, site, added):
    """New players were added with the position from their lineup slot in this
    one match. Read each one's WhoScored profile (works from here, not from
    Render) for his full position list and send it to the site. Failures just
    leave the match-slot position in place."""
    from scrape_new_player_positions import profile_positions
    found = {}
    # with sync_playwright() as p:
    with Camoufox() as p:
        for a in added:
            time.sleep(random.uniform(4, 8))
            try:
                primary, order, note = profile_positions(p, a["whoscored_id"])
            except Exception as e:
                primary, order, note = None, [], str(e)
            if primary:
                found[str(a["whoscored_id"])] = order
                print(f"    {a['name']}: WhoScored profile says {'/'.join(order)}")
            else:
                print(f"    {a['name']}: couldn't read profile positions ({note}) -- keeping "
                      f"{a['position'] or 'none; not pickable until positions are set'}")
    if not found:
        return
    req = urllib.request.Request(
        f"{site}/api/players/positions", method="POST",
        data=json.dumps({"positions": found}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with opener.open(req, timeout=60) as resp:
            print(f"    Positions saved: {json.loads(resp.read()).get('updated')}")
    except urllib.error.HTTPError as e:
        print(f"    Saving positions failed: {e.read().decode()}")


# A total-count check alone let a scrape with an entire side missing through
# (0 home + 20 away > 10), and with --rescrape that deleted the missing
# side's existing rows. Every side always has at least its starting XI.
MIN_PLAYERS_PER_SIDE = 11


def squad_problem(players, home_team, away_team):
    home = sum(1 for p in players if p.get("club") == home_team)
    away = sum(1 for p in players if p.get("club") == away_team)
    if home < MIN_PLAYERS_PER_SIDE or away < MIN_PLAYERS_PER_SIDE:
        return f"only {home} {home_team or 'home'} / {away} {away_team or 'away'} players captured"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--match_id", type=str, required=True,
                     help="One match_id, or a comma-separated list (e.g. 1983546,1983548) to do several in one run")
    ap.add_argument("--gw", type=int, required=True)
    ap.add_argument("--manager_id", type=int, required=True, help="Your manager id (same as the login dropdown)")
    ap.add_argument("--site", type=str, default=DEFAULT_SITE)
    ap.add_argument("--rescrape", action="store_true",
                     help="Delete and replace this match's existing stats instead of skipping "
                          "players already saved -- use this if an earlier scrape (e.g. mid-match) "
                          "left stale/incomplete data that a normal re-run won't overwrite")
    args = ap.parse_args()

    match_ids = [int(m) for m in str(args.match_id).split(',') if m.strip()]

    pin = getpass.getpass("PIN: ")

    cookie_jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))

    print(f"Logging in to {args.site} as manager {args.manager_id}...")
    login(opener, args.site, args.manager_id, pin)
    print("Logged in.")

    succeeded, failed = [], []
    for i, match_id in enumerate(match_ids, start=1):
        print(f"\n[{i}/{len(match_ids)}] match_id={match_id}")
        try:
            players, home_team, away_team, goals_home, goals_away = scrape_match_plain_playwright(match_id)
            problem = squad_problem(players, home_team, away_team)
            if problem:
                print(f"  Scrape incomplete ({problem}) -- NOT uploading this one; re-run it.")
                failed.append(match_id)
                continue
            print(f"  Uploading to {args.site}...")
            result = upload(opener, args.site, match_id, args.gw, home_team, away_team,
                             goals_home, goals_away, players, rescrape=args.rescrape)
            sync = result.pop("players_sync", None) or {}
            print(f"  Done: {result}")
            report_player_sync(sync)
            if sync.get("added"):
                send_profile_positions(opener, args.site, sync["added"])
            succeeded.append(match_id)
        except Exception as e:
            print(f"  Error on match {match_id}: {e}")
            failed.append(match_id)

        if i < len(match_ids):
            pause = random.uniform(*DELAY_BETWEEN_MATCHES_SECONDS)
            print(f"  Pausing {pause:.0f}s before the next match...")
            time.sleep(pause)

    print(f"\n{len(succeeded)}/{len(match_ids)} match(es) uploaded successfully.")
    if failed:
        print(f"Failed/skipped: {failed}")
        sys.exit(1)


if __name__ == '__main__':
    main()
