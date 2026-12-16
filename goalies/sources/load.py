"""Turn cached raw files into database rows."""
import datetime as dt
import json
import re
import unicodedata
from html import unescape
from pathlib import Path

import pandas as pd
from django.conf import settings
from django.db import transaction

from goalies.models import Goalie, GoalieSeason, HockeyRefSeason

RAW = Path(settings.DATA_DIR) / "raw"

# MoneyPuck used dotted codes in older files; Hockey Reference uses a few different codes.
TEAM_FIX = {"L.A": "LAK", "N.J": "NJD", "S.J": "SJS", "T.B": "TBL", "PHX": "ARI", "ATL": "WPG*",
            "VEG": "VGK", "WIN": "WPG", "MDA": "ANA"}


# Source typos: MoneyPuck name -> correct name
NAME_FIX = {"Leevi Merilinen": "Leevi Meriläinen"}


def norm_team(t):
    t = TEAM_FIX.get(t, t)
    return "ATL" if t == "WPG*" else t


def norm_name(s):
    s = unicodedata.normalize("NFKD", s.translate(str.maketrans("øØæÆß", "oOaAs"))).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s)


def current_season():
    today = dt.date.today()
    return today.year if today.month >= 9 else today.year - 1


@transaction.atomic
def load_moneypuck(log=print):
    files = sorted((RAW / "moneypuck").glob("goalies_*.csv"))
    cur = current_season()
    n = 0
    for f in files:
        df = pd.read_csv(f)
        season = int(f.stem.split("_")[1])
        by_sit = {s: g.set_index("playerId") for s, g in df.groupby("situation")}
        allg = by_sit["all"]
        ev = by_sit.get("5on5")
        pk = by_sit.get("4on5")
        allg["name"] = allg["name"].replace(NAME_FIX)
        for pid, r in allg.iterrows():
            g, _ = Goalie.objects.get_or_create(nhl_id=int(pid), defaults={"name": r["name"]})
            if g.name != r["name"] and season >= 2015:
                g.name = r["name"]
                g.save(update_fields=["name"])
            e = ev.loc[pid] if ev is not None and pid in ev.index else None
            p = pk.loc[pid] if pk is not None and pid in pk.index else None
            GoalieSeason.objects.update_or_create(
                goalie=g, season=season,
                defaults=dict(
                    team=norm_team(r["team"]), games_played=int(r["games_played"]),
                    toi_min=float(r["icetime"]) / 60, xga=float(r["xGoals"]), ga=int(r["goals"]),
                    unblocked=int(r["unblocked_shot_attempts"]), shots_on_goal=int(r["ongoal"]),
                    flurry_xga=float(r["flurryAdjustedxGoals"]),
                    low_xga=float(r["lowDangerxGoals"]), med_xga=float(r["mediumDangerxGoals"]),
                    high_xga=float(r["highDangerxGoals"]), low_ga=int(r["lowDangerGoals"]),
                    med_ga=int(r["mediumDangerGoals"]), high_ga=int(r["highDangerGoals"]),
                    low_shots=int(r["lowDangerShots"]), med_shots=int(r["mediumDangerShots"]),
                    high_shots=int(r["highDangerShots"]),
                    x_rebounds=float(r["xRebounds"]), rebounds=int(r["rebounds"]),
                    x_freeze=float(r["xFreeze"]), freeze=int(r["freeze"]),
                    ev_xga=None if e is None else float(e["xGoals"]),
                    ev_ga=None if e is None else int(e["goals"]),
                    ev_sog=None if e is None else int(e["ongoal"]),
                    ev_toi_min=None if e is None else float(e["icetime"]) / 60,
                    pk_xga=None if p is None else float(p["xGoals"]),
                    pk_ga=None if p is None else int(p["goals"]),
                    in_progress=(season == cur),
                ))
            n += 1
    log(f"  loaded {n} MoneyPuck goalie-seasons from {len(files)} files")


@transaction.atomic
def load_bios(log=print):
    n = 0
    for g in Goalie.objects.all():
        f = RAW / "nhlapi" / f"{g.nhl_id}.json"
        if not f.exists():
            continue
        d = json.loads(f.read_text())
        if d.get("birthDate"):
            g.birth_date = dt.date.fromisoformat(d["birthDate"])
        g.height_in = d.get("heightInInches")
        g.weight_lb = d.get("weightInPounds")
        g.catches = d.get("shootsCatches") or ""
        dd = d.get("draftDetails") or {}
        g.draft_year = dd.get("year")
        g.draft_overall = dd.get("overallPick")
        g.current_team = d.get("currentTeamAbbrev") or ""
        g.is_active = bool(d.get("isActive"))
        g.headshot = d.get("headshot") or ""
        g.save()
        n += 1
    log(f"  bios attached to {n} goalies")


ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
CELL_RE = re.compile(r'<t[dh][^>]*data-stat="([a-z_]+)"[^>]*>(.*?)</t[dh]>', re.S)
ID_RE = re.compile(r'data-append-csv="([a-z0-9]+)"')


def _num(s, cast=float):
    s = re.sub(r"<[^>]+>", "", s).strip()
    if s in ("", "--"):
        return None
    try:
        return cast(s)
    except ValueError:
        return None


@transaction.atomic
def load_hockeyref(log=print):
    files = sorted((RAW / "hockeyref").glob("goalies_*.html"))
    # name -> goalie, restricted to people with a MoneyPuck season that year (avoids namesakes)
    mp, by_last = {}, {}
    for gs in GoalieSeason.objects.select_related("goalie"):
        mp.setdefault(gs.season, {})[norm_name(gs.goalie.name)] = gs.goalie
        key = (gs.season, norm_name(gs.goalie.name.split()[-1]), gs.team)
        by_last[key] = None if key in by_last else gs.goalie   # None = ambiguous
    by_hr_id = {g.hockeyref_id: g for g in Goalie.objects.exclude(hockeyref_id="")}
    n = matched = 0
    for f in files:
        season = int(f.stem.split("_")[1])
        h = f.read_text(encoding="utf-8")
        i = h.find('id="goalie_stats"')
        if i < 0:
            continue
        table = h[i:h.find("</table>", i)]
        seen = set()
        for row in ROW_RE.findall(table):
            m = ID_RE.search(row)
            if not m:
                continue
            hid = m.group(1)
            if hid in seen:      # traded goalies: first row is the season total, skip team splits
                continue
            seen.add(hid)
            c = dict(CELL_RE.findall(row))
            name = unescape(re.sub(r"<[^>]+>", "", c.get("name_display", ""))).strip()
            team = re.sub(r"<[^>]+>", "", c.get("team_name_abbr", "")).strip()
            g = (by_hr_id.get(hid) or mp.get(season, {}).get(norm_name(name))
                 or by_last.get((season, norm_name(name.split()[-1]) if name else "", norm_team(team))))
            if g and not g.hockeyref_id:
                g.hockeyref_id = hid
                g.save(update_fields=["hockeyref_id"])
                by_hr_id[hid] = g
            HockeyRefSeason.objects.update_or_create(
                hr_name=hid, season=season,
                defaults=dict(
                    goalie=g, team=norm_team(team), age=_num(c.get("age", ""), int),
                    gp=_num(c.get("goalie_games", ""), int), gs=_num(c.get("goalie_starts", ""), int),
                    wins=_num(c.get("goalie_wins", ""), int), losses=_num(c.get("goalie_losses", ""), int),
                    otl=_num(c.get("goalie_ties", ""), int),
                    ga=_num(c.get("goalie_goals_against", ""), int),
                    sa=_num(c.get("shots_against_goalie", ""), int),
                    saves=_num(c.get("goalie_saves", ""), int),
                    sv_pct=_num(c.get("save_pct_goalie", "")),
                    gaa=_num(c.get("goals_against_avg", "")),
                    shutouts=_num(c.get("goalie_shutouts", ""), int),
                    gps=_num(c.get("gps", "")), minutes=_num(c.get("goalie_min", ""), int),
                    quality_starts=_num(c.get("quality_starts", ""), int),
                    qs_pct=_num(c.get("quality_starts_pct", "")),
                    really_bad_starts=_num(c.get("goalie_really_bad_starts", ""), int),
                    ga_pct_minus=_num(c.get("ga_pct_minus", ""), int),
                    gsaa=_num(c.get("gs_above_avg", "")),
                    gaa_adj=_num(c.get("goals_against_avg_adjusted", "")),
                ))
            n += 1
            matched += g is not None
    log(f"  loaded {n} Hockey Reference goalie-seasons ({matched} matched to MoneyPuck ids)")
