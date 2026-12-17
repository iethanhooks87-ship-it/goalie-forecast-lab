"""Interactive what-if tools, run on stored posterior draws (fast: no refitting)."""
import numpy as np

from goalies.models import ForecastDraws, ModelRun, TeamSeasonEffect

from .units import to_points


def _draws(run, gid, season):
    fd = ForecastDraws.objects.filter(run=run, goalie_id=gid).first()
    if not fd or season not in fd.seasons:
        return None
    return np.asarray(fd.theta[fd.seasons.index(season)])


def season_outlook(run: ModelRun, gid: int, season: int, shots: int, team_pts: float = 0.0, seed=1):
    """Predicted distribution of a full season for one goalie.

    shots:     shots on goal he faces (workload)
    team_pts:  how much his defence helps (+) or hurts (-), in save-% points (0 = average team)
    Adds the two layers of luck a real season has: the team effect is uncertain and goals are random.
    """
    theta = _draws(run, gid, season)
    if theta is None:
        return None
    rng = np.random.default_rng(seed)
    r = run.league["r_ref"]
    sigma_team = run.summary["params"]["sigma_team"]["mean"]
    n = 4000
    th = rng.choice(theta, n)
    team_log = -np.log(1 - team_pts / (100 * r)) if team_pts else 0.0
    u = team_log + rng.normal(0, sigma_team, n)
    xga = shots * r                      # expected goals for an average goalie on this workload
    ga = rng.poisson(xga * np.exp(-th - u))
    gsax = xga - ga
    sv = 1 - ga / shots
    talent_pts = to_points(theta, r)
    # goals are whole numbers, so align bins to that lattice (avoids a jagged histogram)
    lo_, hi_ = np.quantile(gsax, [0.002, 0.998], method="nearest")
    width = max(1, int(round((hi_ - lo_) / 28)))
    hist_edges = np.arange(lo_ - 0.5, hi_ + width + 0.5, width)
    counts, _ = np.histogram(gsax, bins=hist_edges)
    league_sv = 1 - xga / shots
    return {
        "season": season, "shots": shots,
        "talent": {"mean": float(talent_pts.mean()), "lo": float(np.quantile(talent_pts, .1)),
                   "hi": float(np.quantile(talent_pts, .9))},
        "gsax": {"mean": float(gsax.mean()), "lo": float(np.quantile(gsax, .1)), "hi": float(np.quantile(gsax, .9))},
        "sv_pct": {"mean": float(sv.mean()), "lo": float(np.quantile(sv, .1)), "hi": float(np.quantile(sv, .9))},
        "league_sv_pct": float(league_sv),
        "wins": {"mean": float(gsax.mean() / run.league["goals_per_win"])},
        "p_above_avg": float((gsax > 0).mean()),
        "p_plus10": float((gsax >= 10).mean()),
        "p_minus10": float((gsax <= -10).mean()),
        "hist": {"edges": hist_edges.round(1).tolist(), "counts": counts.tolist()},
    }


def head_to_head(run: ModelRun, gid_a: int, gid_b: int, season: int, shots: int, seed=2):
    """Chance A's true talent beats B's, and chance A out-saves B over a season with equal workloads."""
    a, b = _draws(run, gid_a, season), _draws(run, gid_b, season)
    if a is None or b is None:
        return None
    rng = np.random.default_rng(seed)
    r = run.league["r_ref"]
    sigma_team = run.summary["params"]["sigma_team"]["mean"]
    n = 4000
    ta, tb = rng.choice(a, n), rng.choice(b, n)
    xga = shots * r
    ga_a = rng.poisson(xga * np.exp(-ta - rng.normal(0, sigma_team, n)))
    ga_b = rng.poisson(xga * np.exp(-tb - rng.normal(0, sigma_team, n)))
    diff = to_points(ta, r) - to_points(tb, r)
    return {
        "p_talent": float((ta > tb).mean()),
        "p_season": float((ga_a < ga_b).mean() + 0.5 * (ga_a == ga_b).mean()),
        "goals_diff": {"mean": float((ga_b - ga_a).mean()), "lo": float(np.quantile(ga_b - ga_a, .1)),
                       "hi": float(np.quantile(ga_b - ga_a, .9))},
        "talent_diff": {"mean": float(diff.mean()), "lo": float(np.quantile(diff, .1)),
                        "hi": float(np.quantile(diff, .9))},
    }


def team_context_choices(run):
    """Recent team defence effects, so the simulator can drop a goalie onto a real team."""
    s = run.league["last_full_season"]
    return list(TeamSeasonEffect.objects.filter(run=run, season=s).order_by("team").values("team", "mean"))
