import numpy as np
from django.conf import settings
from django.core.cache import cache
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render

from .models import (Contract, EvolvingHockeySeason, Goalie, GoalieSeason, GoalieSummary, HockeyRefSeason,
                     ModelRun, TalentEstimate, TeamSeasonEffect)
from .modeling import simulate


def _run(request=None):
    run = ModelRun.current()
    if run is None:
        raise Http404("Forecasts are being updated. Please check back soon.")
    return run


def season_label(s):
    return f"{s}-{str(s + 1)[2:]}"


def _base_ctx(run):
    cur = run.league["current_season"]
    return {"run": run, "cur": cur, "cur_label": season_label(cur), "next_label": season_label(cur + 1),
            "in_progress": run.league.get("in_progress"), "site_author": settings.SITE_AUTHOR}


def leaderboard(request):
    run = _run()
    cur = run.league["current_season"]
    rows = (GoalieSummary.objects.filter(run=run, last_season__gte=cur - 1)
            .select_related("goalie", "goalie__contract").order_by("-next_mean"))
    data = []
    for s in rows:
        g = s.goalie
        c = getattr(g, "contract", None)
        data.append({
            "id": g.nhl_id, "name": g.name, "team": g.current_team or s.last_team,
            "age": g.age_on(cur), "now": round(s.now_mean, 2), "now_lo": round(s.now_lo80, 2),
            "now_hi": round(s.now_hi80, 2), "next": round(s.next_mean, 2), "next_lo": round(s.next_lo80, 2),
            "next_hi": round(s.next_hi80, 2), "shots": s.career_shots, "gsax": round(s.career_gsax, 1),
            "reb": round(s.rebound_effect, 1) if s.rebound_effect is not None else None,
            "cap": c.cap_hit_m if c else None, "war": round(s.war["wins"], 1) if s.war else None,
            "cpw": round(s.war["cost_per_win"], 1) if s.war and s.war.get("cost_per_win") else None,
            "active_now": s.last_season == cur,
        })
    return render(request, "goalies/leaderboard.html", {**_base_ctx(run), "rows": data,
                                                         "n_contracts": sum(1 for r in data if r["cap"] is not None)})


def goalie_detail(request, nhl_id):
    run = _run()
    g = get_object_or_404(Goalie, nhl_id=nhl_id)
    cur = run.league["current_season"]
    est = list(TalentEstimate.objects.filter(run=run, goalie=g).order_by("season"))
    if not est:
        raise Http404("No estimates for this goalie")
    seasons = {s.season: s for s in GoalieSeason.objects.filter(goalie=g)}
    hr = {h.season: h for h in HockeyRefSeason.objects.filter(goalie=g)}
    eh = {e.season: e for e in EvolvingHockeySeason.objects.filter(goalie=g)}
    summary = GoalieSummary.objects.filter(run=run, goalie=g).first()
    f_by = run.league["goals_per_xg_by_season"]
    table, chart_past, chart_fc = [], [], []
    for e in est:
        s = seasons.get(e.season)
        actual = None
        if s and s.shots_on_goal:
            f = f_by.get(str(e.season), f_by.get(e.season, 1.0))
            actual = 100 * (s.xga * f - s.ga) / s.shots_on_goal   # vs league average that season
        pt = [e.season, round(e.mean, 3), round(e.lo80, 3), round(e.hi80, 3), round(e.lo95, 3), round(e.hi95, 3)]
        if e.kind == "past":
            chart_past.append(pt + [None if actual is None else round(actual, 3),
                                    s.shots_on_goal if s else 0])
        else:
            chart_fc.append(pt)
        if s:
            h = hr.get(e.season)
            x = eh.get(e.season)
            table.append({"season": season_label(e.season), "s": s, "hr": h, "eh": x, "est": e,
                          "actual": actual, "ev_gsax": (s.ev_xga - s.ev_ga) if s.ev_xga is not None else None,
                          "pk_gsax": (s.pk_xga - s.pk_ga) if s.pk_xga is not None else None})
    contract = getattr(g, "contract", None)
    # similar goalies: closest current talent & age among active
    similar = []
    if summary:
        others = GoalieSummary.objects.filter(run=run, last_season__gte=cur - 1).exclude(goalie=g).select_related("goalie")
        age = g.age_on(cur) or 28
        scored = sorted(others, key=lambda o: abs(o.now_mean - summary.now_mean) / 0.25
                        + abs((o.goalie.age_on(cur) or 28) - age) / 3)
        similar = scored[:5]
    fc = [e for e in est if e.kind == "forecast"]
    now = next((e for e in est if e.season == cur), None)
    nxt = next((e for e in est if e.season == cur + 1), None)
    ctx = {**_base_ctx(run), "g": g, "age": g.age_on(cur), "table": table, "summary": summary,
           "contract": contract, "similar": similar, "forecasts": fc, "now": now, "nxt": nxt,
           "chart": {"past": chart_past, "fc": chart_fc, "name": g.name}, "has_eh": bool(eh) and settings.DEBUG,
           "teams": simulate.team_context_choices(run)}
    return render(request, "goalies/goalie_detail.html", ctx)


def compare(request):
    run = _run()
    cur = run.league["current_season"]
    choices = list(GoalieSummary.objects.filter(run=run, last_season__gte=cur - 1)
                   .select_related("goalie").order_by("goalie__name").values_list("goalie_id", "goalie__name"))
    seasons = [(s, season_label(s)) for s in range(cur, cur + 6)]
    return render(request, "goalies/compare.html", {**_base_ctx(run), "choices": choices, "seasons": seasons,
                                                     "preset": request.GET.get("ids", "")})


def simulator(request):
    run = _run()
    cur = run.league["current_season"]
    choices = list(GoalieSummary.objects.filter(run=run, last_season__gte=cur - 1)
                   .select_related("goalie").order_by("goalie__name").values_list("goalie_id", "goalie__name"))
    seasons = [(s, season_label(s)) for s in range(cur, cur + 6)]
    return render(request, "goalies/simulator.html", {**_base_ctx(run), "choices": choices, "seasons": seasons,
                                                       "teams": simulate.team_context_choices(run),
                                                       "preset": request.GET.get("g", "")})


def teams(request):
    run = _run()
    eff = list(TeamSeasonEffect.objects.filter(run=run).order_by("team", "season")
               .values("team", "season", "mean", "lo80", "hi80", "shots"))
    s = run.league["last_full_season"]
    latest = sorted([e for e in eff if e["season"] == s], key=lambda e: -e["mean"])
    return render(request, "goalies/teams.html", {**_base_ctx(run), "effects": eff, "latest": latest,
                                                   "latest_label": season_label(s)})


def _evidence(run):
    """Facts quoted on the Q&A page, computed from the data so they stay true after every refit."""
    key = f"evidence-{run.pk}"
    out = cache.get(key)
    if out:
        return out
    f = run.league["goals_per_xg_by_season"]
    last_full = run.league["last_full_season"]
    rows = {}
    for x in GoalieSeason.objects.filter(season__lte=last_full, shots_on_goal__gte=1000):
        rows[(x.goalie_id, x.season)] = 100 * (x.xga * f[str(x.season)] - x.ga) / x.shots_on_goal
    pairs = [(v, rows[(g, s + 1)]) for (g, s), v in rows.items() if (g, s + 1) in rows]
    a = np.array([p[0] for p in pairs])
    b = np.array([p[1] for p in pairs])
    hot = [(x, y) for x, y in pairs if x >= 1.0]
    ha = np.array([h[0] for h in hot])
    hb = np.array([h[1] for h in hot])
    out = {
        "first": min(s for _, s in rows), "last": last_full,
        "n_pairs": len(pairs), "corr": float(np.corrcoef(a, b)[0, 1]),
        "n_hot": len(hot), "hot_avg": float(ha.mean()), "hot_next": float(hb.mean()),
        "hot_kept": float(hb.mean() / ha.mean()), "hot_worse": float((hb < ha).mean()),
        "hot_goals": float(ha.mean() * 15), "hot_next_goals": float(hb.mean() * 15),
    }
    # luck alone: 95% range of save % for a perfectly average goalie over 1,500 shots, last full season
    lg = GoalieSeason.objects.filter(season=last_full)
    ga, sog = sum(x.ga for x in lg), sum(x.shots_on_goal for x in lg)
    sv = 1 - ga / sog
    sd = (sv * (1 - sv) / 1500) ** 0.5
    out.update({"lg_sv": sv, "luck_lo": sv - 1.96 * sd, "luck_hi": sv + 1.96 * sd})
    cache.set(key, out, 3600)
    return out


def guide(request):
    run = _run()
    bt = ModelRun.objects.filter(label="backtest", is_current=True).first()
    return render(request, "goalies/guide.html", {**_base_ctx(run), "ev": _evidence(run),
                                                   "bt": bt.backtest if bt else None,
                                                   "repl": run.league.get("replacement_pts")})


def about(request):
    run = _run()
    bt = ModelRun.objects.filter(label="backtest", is_current=True).first()
    return render(request, "goalies/about.html", {**_base_ctx(run), "author": settings.SITE_AUTHOR,
                                                  "bt": bt.backtest if bt else None, "first_season": run.league.get("first_season", settings.GOALIE_MODEL["first_season"]),
                                                  "n_goalies": GoalieSeason.objects.filter(xga__gt=0).values("goalie").distinct().count(),
                                                  "n_seasons": f"{GoalieSeason.objects.filter(xga__gt=0).count():,}"})


def model_page(request):
    run = _run()
    bt = ModelRun.objects.filter(label="backtest", is_current=True).first()
    p = run.summary.get("params", {})
    return render(request, "goalies/model.html", {**_base_ctx(run), "p": p, "diag": run.summary,
                                                   "age_curve": run.age_curve, "bt": bt.backtest if bt else None,
                                                   "repl": run.league.get("replacement_pts")})


# ----------------------------------------------------------------------------- JSON API

def api_goalie(request, nhl_id):
    run = _run()
    est = TalentEstimate.objects.filter(run=run, goalie_id=nhl_id).order_by("season")
    g = get_object_or_404(Goalie, nhl_id=nhl_id)
    return JsonResponse({"id": g.nhl_id, "name": g.name, "estimates": [
        {"season": e.season, "kind": e.kind, "mean": e.mean, "lo80": e.lo80, "hi80": e.hi80,
         "lo95": e.lo95, "hi95": e.hi95, "age": e.age, "p_above_avg": e.p_above_avg} for e in est]})


def _int(request, key, default=None, lo=None, hi=None):
    try:
        v = int(request.GET.get(key, default))
    except (TypeError, ValueError):
        v = default
    if v is not None and lo is not None:
        v = max(lo, min(hi, v))
    return v


def api_outlook(request):
    run = _run()
    gid = _int(request, "g")
    season = _int(request, "season", run.league["current_season"] + 1)
    shots = _int(request, "shots", 1500, 100, 2500)
    try:
        team_pts = float(request.GET.get("team_pts", 0))
    except ValueError:
        team_pts = 0.0
    team_pts = max(-1.5, min(1.5, team_pts))
    out = simulate.season_outlook(run, gid, season, shots, team_pts)
    if out is None:
        return JsonResponse({"error": "no forecast for that goalie/season"}, status=404)
    return JsonResponse(out)


def api_h2h(request):
    run = _run()
    season = _int(request, "season", run.league["current_season"] + 1)
    shots = _int(request, "shots", 1500, 100, 2500)
    out = simulate.head_to_head(run, _int(request, "a"), _int(request, "b"), season, shots)
    if out is None:
        return JsonResponse({"error": "no forecast for one of those goalies"}, status=404)
    return JsonResponse(out)
