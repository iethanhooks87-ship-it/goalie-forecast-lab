"""Downloaders. Each one caches raw files under data/raw/ so re-running is cheap and polite.

Sources (used with the site owners' permission):
  * MoneyPuck      - season goalie summaries 2008-09 onward (expected goals, danger splits, rebounds)
  * Hockey Reference - traditional stats (GP, W, SV%, GAA, quality starts, GSAA)
  * NHL public API - bio facts (birth date, height, draft position) keyed by the same player id
Evolving Hockey needs a login, so it is imported from a CSV export instead (see import_evolving_hockey).
"""
import json
import time
from pathlib import Path

import requests
from django.conf import settings

UA = {"User-Agent": "goalie-forecast-portfolio/1.0 (personal research project)"}
RAW = Path(settings.DATA_DIR) / "raw"

MP_URL = "https://moneypuck.com/moneypuck/playerData/seasonSummary/{y}/regular/goalies.csv"
HR_URL = "https://www.hockey-reference.com/leagues/NHL_{y1}_goalies.html"
NHL_URL = "https://api-web.nhle.com/v1/player/{pid}/landing"


def _get(url, tries=4, pause=2.0):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=40)
            if r.status_code == 200:
                return r
            if r.status_code == 404:
                return None
            last = f"HTTP {r.status_code}"
            if r.status_code == 429:  # rate limited: back off hard
                time.sleep(60)
        except requests.RequestException as e:
            last = str(e)
        time.sleep(pause * (2 ** i))
    raise RuntimeError(f"failed {url}: {last}")


def fetch_moneypuck(first, last, refresh_from=None, log=print):
    out = RAW / "moneypuck"
    out.mkdir(parents=True, exist_ok=True)
    for y in range(first, last + 1):
        f = out / f"goalies_{y}.csv"
        if f.exists() and not (refresh_from is not None and y >= refresh_from):
            continue
        r = _get(MP_URL.format(y=y))
        if r is None:
            log(f"  MoneyPuck {y}: not available")
            continue
        f.write_bytes(r.content)
        log(f"  MoneyPuck {y}: {len(r.content)//1024} KB")
        time.sleep(1.0)


def fetch_hockeyref(first, last, refresh_from=None, log=print):
    """Hockey Reference asks for no more than ~20 requests/minute, so we wait 4 s between pages."""
    out = RAW / "hockeyref"
    out.mkdir(parents=True, exist_ok=True)
    for y in range(first, last + 1):
        if y == 2004:  # lockout, no season
            continue
        f = out / f"goalies_{y}.html"
        if f.exists() and not (refresh_from is not None and y >= refresh_from):
            continue
        r = _get(HR_URL.format(y1=y + 1), pause=5)
        if r is None:
            log(f"  Hockey Reference {y}: not available")
            continue
        f.write_text(r.content.decode("utf-8", errors="replace"), encoding="utf-8")
        log(f"  Hockey Reference {y}: ok")
        time.sleep(4.0)


def fetch_nhl_bios(player_ids, log=print):
    out = RAW / "nhlapi"
    out.mkdir(parents=True, exist_ok=True)
    todo = [pid for pid in player_ids if not (out / f"{pid}.json").exists()]
    if todo:
        log(f"  downloading {len(todo)} goalie bios from the NHL (first time only, a few minutes) ...")
    n = 0
    for k, pid in enumerate(todo, 1):
        f = out / f"{pid}.json"
        if k % 25 == 0:
            log(f"    {k} of {len(todo)}")
        r = _get(NHL_URL.format(pid=pid))
        if r is None:
            continue
        d = r.json()
        keep = {k: d.get(k) for k in ("birthDate", "heightInInches", "weightInPounds", "shootsCatches",
                                       "draftDetails", "currentTeamAbbrev", "isActive", "headshot")}
        f.write_text(json.dumps(keep))
        n += 1
        time.sleep(0.15)
    log(f"  NHL API bios: fetched {n} new")
