"""The Bayesian hierarchical goalie model.

Plain-language version
----------------------
For every goalie-season we know how many goals MoneyPuck *expected* the goalie to allow
(expected goals, "xGA", split into low / medium / high danger) and how many he actually allowed.
The model says:

    goals allowed  ~  Poisson( xGA  x  league adjustment  x  team adjustment  /  goalie talent )

  * league adjustment  - one number per season and danger level, soaking up years where
                         scoring league-wide ran hotter or colder than MoneyPuck's xG expected.
  * team adjustment    - one number per team-season: how much a team's defence helps or hurts
                         its goalies beyond what xG already sees (screens, pre-shot passes...).
                         It can be learned because teams have 2-3 goalies and goalies move.
  * goalie talent      - built from three pieces:
        talent(goalie, season) = baseline(goalie) + age curve(age) + drift(goalie, season)
        - baseline:  each goalie's long-run level, "partially pooled" toward the league:
                     with little data he is pulled hard toward average; with lots, his own
                     numbers win. Height and draft slot nudge where the pulling starts.
        - age curve: one shared curve for all goalies (learned from the data).
        - drift:     a slowly wandering term (AR(1)): this year's drift = rho x last year's + noise.
                     rho close to 1 means talent changes are persistent.
    Danger tilt: each goalie may be a bit better/worse on high- vs low-danger shots (shrunk to 0).

A second, smaller piece models rebound control the same way (rebounds vs expected rebounds).

Everything is on a log scale: talent 0.10 means ~10% fewer goals than expected. For display we
convert to *save-percentage points above league average* (1 point = 1 extra save per 100 shots).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DANGERS = ("low", "med", "high")
AGE_CENTER = 28.0


# --------------------------------------------------------------------------- data

def build_frame(qs_seasons, goalies):
    """Turn ORM rows into a tidy goalie-season DataFrame."""
    rows = []
    for s in qs_seasons:
        rows.append(dict(
            gid=s.goalie_id, season=s.season, team=s.team, gp=s.games_played,
            sog=s.shots_on_goal, xga=s.xga, ga=s.ga,
            low_x=s.low_xga, med_x=s.med_xga, high_x=s.high_xga,
            low_g=s.low_ga, med_g=s.med_ga, high_g=s.high_ga,
            xreb=s.x_rebounds, reb=s.rebounds, in_progress=s.in_progress))
    df = pd.DataFrame(rows)
    bio = pd.DataFrame([dict(gid=g.nhl_id, birth=g.birth_date, height=g.height_in,
                             draft=g.draft_overall, name=g.name) for g in goalies])
    df = df.merge(bio, on="gid", how="left")
    df["age"] = [_age(b, s) for b, s in zip(df["birth"], df["season"])]
    return df[df["xga"] > 0].reset_index(drop=True)


def _age(birth, season):
    if birth is None or (isinstance(birth, float) and np.isnan(birth)) or pd.isna(birth):
        return np.nan
    ref_y, ref_m, ref_d = season + 1, 2, 1
    return ref_y - birth.year - ((ref_m, ref_d) < (birth.month, birth.day))


def _z(x):
    x = np.asarray(x, float)
    sd = x.std()
    return np.zeros_like(x) if not np.isfinite(sd) or sd == 0 else (x - x.mean()) / sd


def age_basis(age):
    """Age curve features: linear + quadratic around 28, plus an extra decline term after 32."""
    c = (np.asarray(age, float) - AGE_CENTER) / 5.0
    h = np.maximum(0.0, np.asarray(age, float) - 32.0) / 5.0
    return np.stack([c, c ** 2, h ** 2], axis=-1)


class Design:
    """Index bookkeeping shared by fitting and forecasting."""

    def __init__(self, df: pd.DataFrame):
        df = df.sort_values(["gid", "season"]).reset_index(drop=True)
        # Fill missing ages with the typical age for that career year (rare: missing bio)
        df["age"] = df["age"].fillna(df.groupby("gid")["season"].transform(lambda s: 27 + s - s.min()))
        self.df = df
        self.gids = np.array(sorted(df["gid"].unique()))
        self.g_index = {g: i for i, g in enumerate(self.gids)}
        self.seasons = np.array(sorted(df["season"].unique()))
        self.s_index = {s: i for i, s in enumerate(self.seasons)}
        ts = df[["team", "season"]].drop_duplicates().sort_values(["season", "team"])
        self.teamseasons = list(map(tuple, ts.values))
        self.ts_index = {t: i for i, t in enumerate(self.teamseasons)}

        self.obs_g = df["gid"].map(self.g_index).values
        self.obs_s = df["season"].map(self.s_index).values
        self.obs_ts = np.array([self.ts_index[(t, s)] for t, s in zip(df["team"], df["season"])])
        self.obs_age = age_basis(df["age"].values)

        # Yearly grid per goalie, first season -> last season, gaps included (for the AR(1) drift)
        grid_g, grid_y = [], []
        self.first_grid = {}
        self.last_grid = {}
        for g in self.gids:
            ys = df.loc[df["gid"] == g, "season"]
            y0, y1 = int(ys.min()), int(ys.max())
            self.first_grid[g] = len(grid_g)
            for y in range(y0, y1 + 1):
                grid_g.append(self.g_index[g])
                grid_y.append(y)
            self.last_grid[g] = len(grid_g) - 1
        self.grid_g = np.array(grid_g)
        self.grid_y = np.array(grid_y)
        gpos = {(g, y): k for k, (g, y) in enumerate(zip(self.grid_g, self.grid_y))}
        self.obs_grid = np.array([gpos[(self.g_index[g], s)] for g, s in zip(df["gid"], df["season"])])

        # Position of each grid point within its goalie's career (0, 1, 2, ...) and segment starts
        self.local_t = np.zeros(len(grid_g))
        self.seg_start = np.zeros(len(grid_g), dtype=int)
        for g in self.gids:
            a, b = self.first_grid[g], self.last_grid[g]
            self.local_t[a:b + 1] = np.arange(b - a + 1)
            self.seg_start[a:b + 1] = a
        self.is_first = (self.local_t == 0).astype(float)

        # Goalie-level covariates (standardised): height and draft slot
        bio = df.groupby("gid").first().loc[self.gids]
        h = bio["height"].astype(float)
        h = h.fillna(h.mean())
        h = h.fillna(h.mean() if h.notna().any() else 74.0)
        self.height_z = _z(h)
        pick = bio["draft"].astype(float).fillna(300.0)  # undrafted ~ pick 300
        self.draft_z = _z(-np.log(pick))
        self.cov_stats = {"h": (float(h.mean()), float(h.std() or 1)),
                          "d": (float((-np.log(pick)).mean()), float((-np.log(pick)).std() or 1))}

        # Danger-level outcome arrays (n_obs x 3)
        self.xg = np.stack([df[f"{d}_x"].values for d in DANGERS], 1).clip(1e-3)
        self.goals = np.stack([df[f"{d}_g"].values for d in DANGERS], 1)
        self.xreb = df["xreb"].values.clip(1e-3)
        self.reb = df["reb"].values


# --------------------------------------------------------------------------- model

def build_model(D: Design):
    import pymc as pm
    import pytensor.tensor as pt

    n_g, n_s, n_ts, n_grid = len(D.gids), len(D.seasons), len(D.teamseasons), len(D.grid_g)
    coords = {"goalie": D.gids, "season": D.seasons, "danger": list(DANGERS),
              "teamseason": np.arange(n_ts), "grid": np.arange(n_grid), "age_term": ["lin", "quad", "late"]}
    with pm.Model(coords=coords) as m:
        # League calibration per season x danger (how hot scoring ran vs xG)
        league = pm.Normal("league", 0.0, 0.15, dims=("season", "danger"))

        # Goalie baselines (partially pooled), nudged by height and draft slot
        sigma_base = pm.HalfNormal("sigma_base", 0.15)
        b_height = pm.Normal("b_height", 0.0, 0.05)
        b_draft = pm.Normal("b_draft", 0.0, 0.05)
        z_base = pm.Normal("z_base", 0.0, 1.0, dims="goalie")
        base = pm.Deterministic("base", b_height * D.height_z + b_draft * D.draft_z + sigma_base * z_base,
                                dims="goalie")

        # Shared age curve
        b_age = pm.Normal("b_age", 0.0, 0.1, dims="age_term")

        # AR(1) drift of talent across seasons
        # rho capped at 0.95: the baseline already carries each goalie's permanent level,
        # so the drift only needs to describe deviations that fade.
        rho = pm.Deterministic("rho", 0.95 * pm.Beta("rho_raw", 6.0, 3.0))
        sigma_drift = pm.HalfNormal("sigma_drift", 0.05)
        z_drift = pm.Normal("z_drift", 0.0, 1.0, dims="grid")
        # AR(1) in closed form: w_t = rho^t * sum_{j<=t} rho^-j * e_j  (within each career), O(n)
        # first season's drift has the same spread as one year's step (baseline holds the level)
        e = sigma_drift * z_drift
        a = e * rho ** (-D.local_t)
        cs = pt.cumsum(a)
        before = cs[D.seg_start] - a[D.seg_start]
        drift = (cs - before) * rho ** D.local_t
        drift_obs = drift[D.obs_grid]

        # Danger tilt per goalie (shrunk toward zero, centred across the three bins)
        sigma_tilt = pm.HalfNormal("sigma_tilt", 0.05)
        z_tilt = pm.Normal("z_tilt", 0.0, 1.0, dims=("goalie", "danger"))
        tilt_raw = sigma_tilt * z_tilt
        tilt = pm.Deterministic("tilt", tilt_raw - tilt_raw.mean(axis=1, keepdims=True),
                                dims=("goalie", "danger"))

        # Team-season defence effect
        sigma_team = pm.HalfNormal("sigma_team", 0.05)
        z_team = pm.Normal("z_team", 0.0, 1.0, dims="teamseason")
        team = pm.Deterministic("team", sigma_team * z_team, dims="teamseason")

        talent = base[D.obs_g] + pt.dot(D.obs_age, b_age) + drift_obs  # per obs row
        pm.Deterministic("talent_obs", talent)
        log_mu = (np.log(D.xg) + league[D.obs_s] - talent[:, None] - tilt[D.obs_g]
                  - team[D.obs_ts][:, None])
        pm.Poisson("goals", mu=pt.exp(log_mu), observed=D.goals)

        # Rebound control (separate, simpler hierarchy)
        reb_league = pm.Normal("reb_league", 0.0, 0.2, dims="season")
        sigma_reb = pm.HalfNormal("sigma_reb", 0.15)
        z_reb = pm.Normal("z_reb", 0.0, 1.0, dims="goalie")
        reb_skill = pm.Deterministic("reb_skill", sigma_reb * z_reb, dims="goalie")
        phi = pm.HalfNormal("reb_phi", 50.0) + 5.0
        pm.NegativeBinomial("rebounds", mu=D.xreb * pt.exp(reb_league[D.obs_s] - reb_skill[D.obs_g]),
                            alpha=phi, observed=D.reb)
        # z_drift at the end of each career is needed for forecasting; keep as named var (already).
    return m


def fit(D: Design, draws=1000, tune=1000, chains=4, seed=7, save_as="last_fit.nc"):
    import pymc as pm
    m = build_model(D)
    with m:
        kw = dict(draws=draws, tune=tune, chains=chains, cores=min(chains, 4), target_accept=0.95,
                  random_seed=seed, progressbar=False)
        try:  # nutpie (Rust NUTS) is several times faster when installed
            import nutpie  # noqa: F401
            idata = pm.sample(nuts_sampler="nutpie", **kw)
        except ImportError:
            idata = pm.sample(idata_kwargs={"log_likelihood": False}, **kw)
    if not save_as:
        return m, idata
    try:
        from django.conf import settings
        idata.to_netcdf(str(settings.DATA_DIR / "model" / save_as), engine="h5netcdf")
    except Exception as e:  # saving is a convenience for offline diagnostics only
        print(f"  (could not save posterior to disk: {e})")
    return m, idata


# --------------------------------------------------------------------------- post-processing

def flat(idata, name):
    """Posterior draws stacked over chains -> array with draws first."""
    a = idata.posterior[name].values
    return a.reshape((-1,) + a.shape[2:])


def diagnostics(idata):
    import arviz as az
    names = ["sigma_base", "b_height", "b_draft", "b_age", "rho", "sigma_drift", "sigma_tilt",
             "sigma_team", "sigma_reb"]
    s = az.summary(idata, var_names=names, round_to=4)
    worst = az.summary(idata, var_names=["z_base", "z_drift", "z_team"], round_to=4)
    try:
        div = int(idata.sample_stats["diverging"].values.sum())
    except (KeyError, AttributeError):
        div = 0
    lo_c = next(c for c in s.columns if c.endswith(("_lb", "3%", "lower")) or c.startswith("hdi_"))
    hi_c = next(c for c in s.columns if c.endswith(("_ub", "97%", "upper")) or (c.startswith("hdi_") and c != lo_c))
    return {
        "params": {k: {"mean": float(s.loc[k, "mean"]), "sd": float(s.loc[k, "sd"]), "lo": float(s.loc[k, lo_c]),
                       "hi": float(s.loc[k, hi_c]), "r_hat": float(s.loc[k, "r_hat"]),
                       "ess_bulk": float(s.loc[k, "ess_bulk"])} for k in s.index},
        "interval": lo_c.split("_")[0],
        "max_rhat": float(max(s["r_hat"].max(), worst["r_hat"].max())),
        "min_ess_bulk": float(min(s["ess_bulk"].min(), worst["ess_bulk"].min())),
        "divergences": div,
        "n_draws": int(idata.posterior.sizes["chain"] * idata.posterior.sizes["draw"]),
    }


def drift_at_grid(idata, D: Design):
    """Reconstruct the AR(1) drift at every grid point for every draw (draws x n_grid)."""
    rho = flat(idata, "rho")
    sd = flat(idata, "sigma_drift")
    z = flat(idata, "z_drift")
    n_draw, n_grid = z.shape
    out = np.zeros_like(z)
    for k in range(n_grid):
        if D.is_first[k]:
            out[:, k] = sd * z[:, k]
        else:
            out[:, k] = rho * out[:, k - 1] + sd * z[:, k]
    return out


def league_reference(D: Design, talent_obs):
    """Per draw and season: xG-weighted mean talent of everyone who played (= 'league average goalie')."""
    ref = np.zeros((talent_obs.shape[0], len(D.seasons)))
    w = D.df["xga"].values
    for si, s in enumerate(D.seasons):
        idx = np.where(D.obs_s == si)[0]
        ref[:, si] = (talent_obs[:, idx] * w[idx]).sum(1) / w[idx].sum()
    return ref


def to_points(theta_rel, r):
    """log-scale talent relative to league -> save-% points above league average.

    r = goals a league-average goalie allows per shot on goal (1 - league save %).
    He allows r per shot; a goalie better by theta_rel allows r * e^-theta_rel; the gap per 100 shots
    is the save-% points."""
    return 100.0 * r * (1.0 - np.exp(-theta_rel))


def project(idata, D: Design, goalie_ages, target_seasons, rng, max_draws=1000):
    """Talent draws (log scale, NOT yet relative to league) for each goalie and target season.

    goalie_ages: {gid: {season: age}}
    returns {gid: array(n_draw, len(target_seasons))}
    """
    base = flat(idata, "base")
    b_age = flat(idata, "b_age")
    rho = flat(idata, "rho")
    sd = flat(idata, "sigma_drift")
    drift = drift_at_grid(idata, D)
    n = base.shape[0]
    pick = rng.choice(n, size=min(n, max_draws), replace=False)
    out = {}
    for g in D.gids:
        gi = D.g_index[g]
        kL = D.last_grid[g]
        yL = D.grid_y[kL]
        wL = drift[pick, kL]
        res = np.zeros((len(pick), len(target_seasons)))
        w = wL.copy()
        y_prev = yL
        for j, S in enumerate(target_seasons):
            if S <= yL:
                # season already on the grid: use fitted drift there
                k = D.first_grid[g] + (S - D.grid_y[D.first_grid[g]])
                w_S = drift[pick, k] if S >= D.grid_y[D.first_grid[g]] else np.full(len(pick), np.nan)
            else:
                h = S - y_prev
                r_ = rho[pick]
                w = (r_ ** h) * w + sd[pick] * np.sqrt((1 - r_ ** (2 * h)) / (1 - r_ ** 2)) * rng.standard_normal(len(pick))
                y_prev = S
                w_S = w
            a = goalie_ages.get(g, {}).get(S)
            if a is None:
                a = AGE_CENTER
            res[:, j] = base[pick, gi] + b_age[pick] @ age_basis(a) + w_S
        out[g] = res
    return out, pick
