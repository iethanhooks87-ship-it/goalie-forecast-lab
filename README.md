# Goalie Forecast Lab

A Django platform that forecasts NHL goalie performance and
answers the front-office question: *how good will this goalie be over the next few years, how sure
are we, and what is his contract worth?*

![Leaderboard](docs/screenshots/leaderboard.png)

**Key results** (out-of-sample backtest: trained through 2023-24, forecast 2024-25 and 2025-26, 135 goalie-seasons):

| Method | Typical miss (RMSE, save-% points) | Correlation with what happened |
|---|---|---|
| **This model** | **1.105** | **0.24** |
| Marcel-style weighted average | 1.152 | 0.17 |
| Everyone is average | 1.135 | 0.00 |
| Career average | 1.428 | 0.18 |
| Last season repeats | 1.757 | 0.02 |

81% of real seasons (110 of 135) landed inside the model's 80% range, so its uncertainty is honest.
Both fits pass the standard convergence checks (R-hat under 1.01, effective sample size over 400).

| Goalie profile | Season simulator |
|---|---|
| ![Goalie profile](docs/screenshots/goalie.png) | ![Season simulator](docs/screenshots/simulator.png) |

**Built using:** Python, pandas, PyMC (Bayesian MCMC), ArviZ, Django, SQLite, vanilla JavaScript charts.

## What's inside

| Page | What it does |
|---|---|
| **Leaderboard** | Every recent goalie: talent now, next-season forecast with 80% range, career GSAx, rebound control, cap hit, contract WAR, $ per win. Search, filter, sort, tick goalies to compare. |
| **Goalie profile** | Talent history and 5-year forecast chart, probability of being above average or elite, interactive season outlook (shots slider + "put him on team X"), skill profile (danger tilt, rebound control), contract value by season, similar goalies, full season table (Hockey Reference + MoneyPuck, plus Evolving Hockey GAR in local/debug mode only). |
| **Compare** | Overlay up to 6 goalies; head-to-head odds (true talent, and a real season with luck). |
| **Season simulator** | 4,000 simulated seasons for any goalie, workload and team defence. |
| **Team defence** | Each team-season's effect on its goalies beyond expected goals. |
| **Methodology** | Plain-language explanation, age curve, limits, out-of-sample backtest vs simple baselines; equation, learned parameters and sampler checks in a collapsed "Technical details" box. |
| **About** | Who built it, the question it answers, and how it's built. Name and links come from `SITE_AUTHOR` in `goalieproj/settings.py`. |
| **Q&A / glossary** | How to read the numbers, common questions (answered with live figures from the data) and a glossary. The "?" links across the site jump here. |

JSON endpoints: `/api/goalie/<id>/`, `/api/outlook/?g=&season=&shots=&team_pts=`, `/api/h2h/?a=&b=&season=&shots=`.

## The model (short version)

```
goals[goalie, season, danger] ~ Poisson( xG × e^league[season,danger] × e^-team[team,season] × e^-talent × e^-tilt[goalie,danger] )
talent[goalie, season] = baseline[goalie] + age_curve(age) + drift[goalie, season]
baseline ~ Normal(b_height·height + b_draft·draft_slot, sigma_base)   # partial pooling
drift    = AR(1): drift_t = rho·drift_(t-1) + Normal(0, sigma_drift)    # gaps in a career handled
rebounds ~ NegBinomial( xRebounds × e^league_reb[season] × e^-rebound_skill[goalie] )   # separate rebound-control piece
```

* Fit with NUTS MCMC (PyMC, using the nutpie sampler when installed): 4 chains × 4,000 draws after 2,000 warm-up
  steps each (16,000 draws in total). Settings live in `GOALIE_MODEL`.
* The AR(1) drift is written in closed form with a cumulative sum, so it's fast.
* Forecasts roll every posterior draw forward (aging + future drift). The simulator adds team-effect
  uncertainty and Poisson goal luck.
* Display unit: save-% points vs a league-average goalie (the xG-weighted average talent of everyone who played),
  scaled by the league's actual goals per shot. +1.0 = 1 extra save per 100 shots.
* Replacement level = shot-weighted talent of goalies outside each season's top 64 by games played
  (about two per team), over the last 3 full seasons. Wins = goals / 6.

## Data

| Source | What | How |
|---|---|---|
| MoneyPuck | Goalie season summaries 2008-09 onward: xGA by danger, GA, shots, rebounds, freezes, 5v5 / PK splits | `fetch_data` (cached in `data/raw/moneypuck`) |
| Hockey Reference | GP, GS, W-L-OT, SV%, GAA, SO, quality starts, really bad starts, GSAA, GA%- | `fetch_data` (4 s between pages) |
| NHL API | Birth date, height, draft slot, current team, headshot | `fetch_data` |
| Evolving Hockey | GAR / GSAx (login required) | export a CSV, then `import_evolving_hockey` |
| Contracts | Cap hits from public contract reports (PuckPedia, NHL.com), December 2026; spot-checked against team announcements | `data/contracts.json` → `load_contracts` |

## Run it

Needs Python 3.13 (on a Mac use `python3`, on Windows `py`).

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py fetch_data          # ~3 min first time (Hockey Reference is rate-limited on purpose)
python manage.py load_contracts
python manage.py fit_model           # MCMC
python manage.py backtest            # optional: out-of-sample check shown on the model page
DJANGO_DEBUG=1 python manage.py runserver   # local: debug mode, /admin/ and imported EH data on
```

Without `DJANGO_DEBUG=1` the site runs in public mode (debug off, no `/admin/`, Evolving Hockey column hidden).
On Windows PowerShell use `$env:DJANGO_DEBUG="1"` before `py manage.py runserver`.

### Hosting it

Step-by-step guide for the free PythonAnywhere plan: **[DEPLOY_PYTHONANYWHERE.md](DEPLOY_PYTHONANYWHERE.md)**.
The website only needs `requirements-web.txt` (Django, numpy, WhiteNoise, about 110 MB); the model runs on your
own computer and you upload the updated database.

### Public deploy settings

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Required in production (a random one is generated per start otherwise, which logs everyone out on restart). |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated domain names, e.g. `goalies.example.com`. |
| `DJANGO_HTTPS=1` | Turns on HTTPS redirect, secure cookies and HSTS. Only once the site is served over HTTPS. |

Run `python manage.py collectstatic` once; WhiteNoise serves the CSS/JS. `python manage.py check --deploy` should show only the two optional HSTS warnings (subdomains, preload).

Weekly in-season update: `python manage.py fetch_data --refresh-current && python manage.py fit_model`.

Model assumptions (draws, forecast horizon, goals per win, league minimum salary) live in
`GOALIE_MODEL` in `goalieproj/settings.py`.

## Code map

```
goalies/sources/fetch.py      downloaders (cached)
goalies/sources/load.py       raw files -> database, name/team matching
goalies/modeling/bayes.py     the PyMC model, diagnostics, forecasting
goalies/modeling/pipeline.py  fit -> estimates, forecasts, team effects, contract value
goalies/modeling/simulate.py  season outlook + head-to-head on stored posterior draws
goalies/modeling/units.py     save-% points conversion (shared, numpy only)
deploy/                       PythonAnywhere WSGI file + upload-zip builder
goalies/management/commands/  fetch_data, load_contracts, fit_model, backtest, import_evolving_hockey
goalies/templates, static/    pages + a tiny dependency-free SVG chart library
```

## Limits

Regular season only; MoneyPuck's xG model is taken as given; team vs goalie separation is weaker for
goalies who never changed teams; a goalie traded mid-season is credited to his last team for that season
(MoneyPuck season totals); one shared age curve; contract value assumes fixed workloads.
