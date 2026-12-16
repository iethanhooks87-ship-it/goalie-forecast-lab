"""Fit the model and write every result the website needs into the database."""
from __future__ import annotations

import numpy as np
from django.conf import settings
from django.db import transaction

from goalies.models import (Contract, ForecastDraws, Goalie, GoalieSeason, GoalieSummary, ModelRun,
                            TalentEstimate, TeamSeasonEffect)
from goalies.sources.load import current_season

from . import bayes

CFG = settings.GOALIE_MODEL
STORE_DRAWS = 400


def q(a, p):
    return np.quantile(a, p, axis=0)


def league_rates(D):
    """Per season, across all goalies:
    r = actual goals per shot on goal (1 - league save %): what a league-average goalie allows,
        and so the right scale for 'save-% points vs a league-average goalie';
    f = actual goals / MoneyPuck xG (how far xG ran hot or cold that season)."""
    df = D.df
    g = df.groupby("season").agg(xga=("xga", "sum"), sog=("sog", "sum"), ga=("ga", "sum"))
    r = (g["ga"] / g["sog"]).to_dict()
    f = (g["ga"] / g["xga"]).to_dict()
    return r, f


def fit_run(last_season=None, log=print, draws=None, tune=None, chains=None, save_as="last_fit.nc"):
    last_season = last_season or current_season()
    seasons = GoalieSeason.objects.filter(season__gte=CFG["first_season"], season__lte=last_season)
    df = bayes.build_frame(seasons.select_related("goalie"), Goalie.objects.all())
    D = bayes.Design(df)
    log(f"  {len(df)} goalie-seasons, {len(D.gids)} goalies, {len(D.teamseasons)} team-seasons, "
        f"{len(D.grid_g)} drift points")
    _, idata = bayes.fit(D, draws=draws or CFG["draws"], tune=tune or CFG["tune"],
                         chains=chains or CFG["chains"], save_as=save_as)
    return D, idata


def ages_for(gids, seasons):
    out = {}
    for g in Goalie.objects.filter(nhl_id__in=list(gids)):
        out[g.nhl_id] = {s: g.age_on(s) for s in seasons}
    return out


@transaction.atomic
def save_run(D, idata, label="main", log=print):
    rng = np.random.default_rng(11)
    diag = bayes.diagnostics(idata)
    r_season, f_season = league_rates(D)
    last_data = int(D.seasons.max())
    in_progress = bool(D.df.loc[D.df["season"] == last_data, "in_progress"].any())
    cur = last_data                         # "now" season
    last_full = last_data - 1 if in_progress else last_data
    r_ref = r_season[last_full]

    talent_obs = bayes.flat(idata, "talent_obs")                  # draws x obs
    ref = bayes.league_reference(D, talent_obs)                    # draws x season
    rel = talent_obs - ref[:, D.obs_s]
    r_obs = np.array([r_season[s] for s in D.df["season"]])
    pts_obs = bayes.to_points(rel, r_obs)                          # draws x obs

    ModelRun.objects.filter(label=label).update(is_current=False)
    run = ModelRun.objects.create(label=label, last_season=last_data, summary=diag, league={
        "r_by_season": {int(k): round(v, 5) for k, v in r_season.items()},
        "goals_per_xg_by_season": {int(k): round(v, 4) for k, v in f_season.items()},
        "current_season": cur, "last_full_season": last_full, "in_progress": in_progress,
        "r_ref": r_ref, "goals_per_win": CFG["goals_per_win"],
    })

    # ---- replacement level: goalies outside each season's top-64 by games, last 3 full seasons
    df = D.df
    rows = []
    for s in range(last_full - 2, last_full + 1):
        sub = df[df["season"] == s].sort_values("gp", ascending=False)
        rows += list(sub.index[64:])
    w = df.loc[rows, "sog"].values
    repl = (pts_obs[:, rows] * w).sum(1) / w.sum()                 # draws
    run.league["replacement_pts"] = float(repl.mean())

    # ---- past-season estimates
    est = []
    for i, row in df.iterrows():
        p = pts_obs[:, i]
        est.append(TalentEstimate(
            run=run, goalie_id=int(row.gid), season=int(row.season), kind="past",
            age=None if np.isnan(row.age) else int(row.age),
            mean=float(p.mean()), lo80=float(q(p, .1)), hi80=float(q(p, .9)),
            lo95=float(q(p, .025)), hi95=float(q(p, .975)),
            p_above_avg=float((p > 0).mean()), p_elite=float((p >= 0.5).mean())))

    # ---- forecasts for goalies seen in the last 3 seasons
    recent = sorted(df.loc[df["season"] >= last_data - 2, "gid"].unique())
    horizon = list(range(cur, cur + CFG["forecast_years"] + 1))
    ages = ages_for(recent, horizon)
    proj, pick = bayes.project(idata, D, ages, horizon, rng)
    ref_future = ref[pick, D.s_index[last_full]]
    have = set(zip(df["gid"], df["season"]))
    draws_rows = []
    for g in recent:
        rel_g = proj[g] - ref_future[:, None]
        pts_g = bayes.to_points(rel_g, r_ref)
        # where a season already has data, keep the fitted (consistent) draws instead
        for j, S in enumerate(horizon):
            if (g, S) in have:
                continue
            p = pts_g[:, j]
            est.append(TalentEstimate(
                run=run, goalie_id=int(g), season=S, kind="forecast", age=ages[g].get(S),
                mean=float(p.mean()), lo80=float(q(p, .1)), hi80=float(q(p, .9)),
                lo95=float(q(p, .025)), hi95=float(q(p, .975)),
                p_above_avg=float((p > 0).mean()), p_elite=float((p >= 0.5).mean())))
        sub = rng.choice(len(pick), size=min(STORE_DRAWS, len(pick)), replace=False)
        draws_rows.append(ForecastDraws(run=run, goalie_id=int(g), seasons=horizon,
                                        theta=[np.round(rel_g[sub, j], 4).tolist() for j in range(len(horizon))]))
    TalentEstimate.objects.bulk_create(est, batch_size=2000)
    ForecastDraws.objects.bulk_create(draws_rows, batch_size=200)

    # ---- age curve (points relative to age 28)
    b_age = bayes.flat(idata, "b_age")
    curve = []
    for a in range(19, 42):
        p = bayes.to_points(b_age @ bayes.age_basis(a), r_ref)
        curve.append([a, float(p.mean()), float(q(p, .1)), float(q(p, .9))])
    run.age_curve = curve

    # ---- team-season defence effects (+ = team makes its goalies look better)
    team = bayes.flat(idata, "team")
    shots_ts = df.groupby(["team", "season"])["sog"].sum().to_dict()
    TeamSeasonEffect.objects.bulk_create([
        TeamSeasonEffect(run=run, team=t, season=int(s), mean=float(p.mean()), lo80=float(q(p, .1)),
                         hi80=float(q(p, .9)), shots=int(shots_ts[(t, s)]))
        for k, (t, s) in enumerate(D.teamseasons)
        for p in [bayes.to_points(team[:, k], r_season[s])]])

    # ---- per-goalie summary (leaderboard)
    reb = bayes.flat(idata, "reb_skill")
    tilt = bayes.flat(idata, "tilt")
    est_by = {}
    for e in est:
        est_by[(e.goalie_id, e.season)] = e
    summaries = []
    for g in D.gids:
        gi = D.g_index[g]
        rows_g = df[df["gid"] == g]
        last_s = int(rows_g["season"].max())
        now = est_by.get((g, cur)) or est_by.get((g, last_s))
        nxt = est_by.get((g, cur + 1)) or now
        rb = 100 * (1 - np.exp(-reb[:, gi]))
        tl = {d: float((100 * (1 - np.exp(-tilt[:, gi, k]))).mean()) for k, d in enumerate(bayes.DANGERS)}
        summaries.append(GoalieSummary(
            run=run, goalie_id=int(g), now_mean=now.mean, now_lo80=now.lo80, now_hi80=now.hi80,
            next_mean=nxt.mean, next_lo80=nxt.lo80, next_hi80=nxt.hi80,
            career_shots=int(rows_g["sog"].sum()), career_gsax=float((rows_g["xga"] - rows_g["ga"]).sum()),
            last_team=rows_g.iloc[-1]["team"], last_season=last_s,
            rebound_effect=float(rb.mean()), rebound_lo80=float(q(rb, .1)), rebound_hi80=float(q(rb, .9)),
            danger_tilt=tl))
    GoalieSummary.objects.bulk_create(summaries)

    # ---- contract value (wins above replacement over the remaining deal)
    gpw = CFG["goals_per_win"]
    min_sal = CFG["league_min_salary_m"]
    repl_pick = repl[pick]
    by_g = {s.goalie_id: s for s in run.summaries.all()}
    for c in Contract.objects.select_related("goalie"):
        g = c.goalie_id
        if g not in proj:
            continue
        seasons = [S for S in c.seasons_remaining(cur) if S in horizon]
        if not seasons:
            continue
        total = np.zeros(len(pick))
        per = []
        cap_total = 0.0
        for S in seasons:
            j = horizon.index(S)
            pts = bayes.to_points(proj[g][:, j] - ref_future, r_ref)
            if (g, S) in have:   # season with data: use fitted posterior for that season
                k = int(np.where((df["gid"] == g) & (df["season"] == S))[0][0])
                pts = pts_obs[pick, k]
            wins = c.role_shots * (pts - repl_pick) / 100.0 / gpw
            total += wins
            cap = c.cap_hit_for(S) or 0.0
            cap_total += cap
            per.append({"season": S, "wins": float(wins.mean()), "lo": float(q(wins, .1)),
                        "hi": float(q(wins, .9)), "cap": cap})
        mean = float(total.mean())
        extra = cap_total - min_sal * len(seasons)
        s = by_g.get(g)
        if s:
            s.war = {"seasons": len(seasons), "wins": mean, "lo": float(q(total, .1)), "hi": float(q(total, .9)),
                     "cap_total": cap_total, "cost_per_win": (extra / mean) if mean > 0.5 else None,
                     "per_season": per}
            s.save(update_fields=["war"])
    run.save()
    log(f"  saved run #{run.pk}: {len(est)} talent estimates, {len(draws_rows)} goalies with forecast draws")
    log(f"  diagnostics: max R-hat {diag['max_rhat']:.3f}, min ESS {diag['min_ess_bulk']:.0f}, "
        f"divergences {diag['divergences']}")
    return run
