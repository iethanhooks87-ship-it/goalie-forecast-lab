"""python manage.py backtest --train-through 2023

Refit the model on seasons up to --train-through, forecast the following seasons, and compare
with what actually happened and with simple rules of thumb. Results show on the "How the model works" page.
"""
import numpy as np
from django.core.management.base import BaseCommand

from goalies.models import Goalie, GoalieSeason, ModelRun
from goalies.modeling import bayes, pipeline


def wrmse(pred, act, w):
    return float(np.sqrt(np.sum(w * (pred - act) ** 2) / np.sum(w)))


def wcorr(x, y, w):
    mx, my = np.average(x, weights=w), np.average(y, weights=w)
    c = np.average((x - mx) * (y - my), weights=w)
    return float(c / np.sqrt(np.average((x - mx) ** 2, weights=w) * np.average((y - my) ** 2, weights=w)))


class Command(BaseCommand):
    help = "Out-of-sample test of the forecasts against naive baselines."

    def add_arguments(self, p):
        p.add_argument("--train-through", type=int, default=2023)
        p.add_argument("--test-seasons", type=int, default=2)
        p.add_argument("--min-shots", type=int, default=400)
        p.add_argument("--draws", type=int, help="default: same as the main model (GOALIE_MODEL)")
        p.add_argument("--tune", type=int, help="default: same as the main model (GOALIE_MODEL)")

    def handle(self, train_through, test_seasons, min_shots, draws, tune, **kw):
        log = self.stdout.write
        rng = np.random.default_rng(5)
        tests = list(range(train_through + 1, train_through + 1 + test_seasons))
        log(f"Fitting on seasons through {train_through} ...")
        D, idata = pipeline.fit_run(last_season=train_through, log=log, draws=draws, tune=tune,
                                    save_as="backtest_fit.nc")
        diag = bayes.diagnostics(idata)
        if diag["max_rhat"] > 1.01 or diag["min_ess_bulk"] < 400:
            self.stderr.write(self.style.ERROR(
                f"  WARNING: sampler did not converge (max R-hat {diag['max_rhat']:.3f}, min ESS "
                f"{diag['min_ess_bulk']:.0f}). Results are not reliable; rerun before publishing."))
        r_season, _ = pipeline.league_rates(D)
        talent_obs = bayes.flat(idata, "talent_obs")
        ref = bayes.league_reference(D, talent_obs)

        # league factors for the test seasons (from everyone who played)
        f_s = {}
        for s in tests:
            qs = GoalieSeason.objects.filter(season=s)
            f_s[s] = sum(x.ga for x in qs) / sum(x.xga for x in qs)
        # league factors for training seasons, for the baselines
        allf = {}
        for s in range(2008, train_through + 1):
            qs = GoalieSeason.objects.filter(season=s)
            allf[s] = sum(x.ga for x in qs) / sum(x.xga for x in qs)

        test_rows = list(GoalieSeason.objects.filter(season__in=tests, shots_on_goal__gte=min_shots)
                         .select_related("goalie"))
        gids = sorted({t.goalie_id for t in test_rows})
        ages = pipeline.ages_for(gids, tests)
        known = [g for g in gids if g in D.g_index]
        proj, pick = bayes.project(idata, D, ages, tests, rng)
        ref_last = ref[pick, D.s_index[train_through]]
        r_ref = r_season[train_through]
        sigma_team = bayes.flat(idata, "sigma_team")[pick]

        # newcomers: draw from the population (hierarchical prior + covariates)
        base_cov = {"b_height": bayes.flat(idata, "b_height")[pick], "b_draft": bayes.flat(idata, "b_draft")[pick],
                    "sigma_base": bayes.flat(idata, "sigma_base")[pick], "b_age": bayes.flat(idata, "b_age")[pick],
                    "rho": bayes.flat(idata, "rho")[pick], "sd": bayes.flat(idata, "sigma_drift")[pick]}
        hs, ds = D.cov_stats["h"], D.cov_stats["d"]
        for g in gids:
            if g in proj:
                continue
            go = Goalie.objects.get(nhl_id=g)
            hz = ((go.height_in or hs[0]) - hs[0]) / hs[1]
            dz = (-np.log(go.draft_overall or 300) - ds[0]) / ds[1]
            n = len(pick)
            base = base_cov["b_height"] * hz + base_cov["b_draft"] * dz + base_cov["sigma_base"] * rng.standard_normal(n)
            stat = base_cov["sd"] * rng.standard_normal(n)   # first-season drift, as in the model
            proj[g] = np.stack([base + base_cov["b_age"] @ bayes.age_basis(ages[g].get(S) or 25) + stat
                                for S in tests], 1)

        hist = {}
        for s in GoalieSeason.objects.filter(season__lte=train_through, goalie_id__in=gids):
            hist.setdefault(s.goalie_id, []).append(s)

        out, scatter = [], []
        for t in test_rows:
            g, S = t.goalie_id, t.season
            act = 100 * (t.xga * f_s[S] - t.ga) / t.shots_on_goal
            th = proj[g][:, tests.index(S)] - ref_last
            pred = float(bayes.to_points(th, r_ref).mean())
            # predictive check: simulate the season's goals given his actual workload
            u = rng.normal(0, sigma_team)
            ga_sim = rng.poisson(t.xga * f_s[S] * np.exp(-th - u))
            sim = 100 * (t.xga * f_s[S] - ga_sim) / t.shots_on_goal
            lo, hi = np.quantile(sim, [.1, .9])
            h = sorted(hist.get(g, []), key=lambda x: x.season)
            gs = lambda x: x.xga * allf[x.season] - x.ga
            last = [x for x in h if x.season == train_through]   # most recent season before the test window
            last_pts = 100 * gs(last[0]) / last[0].shots_on_goal if last and last[0].shots_on_goal else 0.0
            career = 100 * sum(gs(x) for x in h) / max(1, sum(x.shots_on_goal for x in h)) if h else 0.0
            wts = {train_through: 3, train_through - 1: 2, train_through - 2: 1}
            num = sum(wts.get(x.season, 0) * gs(x) for x in h)
            den = sum(wts.get(x.season, 0) * x.shots_on_goal for x in h) + 3000
            marcel = 100 * num / den
            out.append(dict(act=act, model=pred, last=last_pts, career=career, marcel=marcel, avg=0.0,
                            w=t.shots_on_goal, inside=lo <= act <= hi, new=g not in D.g_index))
            scatter.append([round(pred, 3), round(act, 3), t.shots_on_goal, t.goalie.name, f"{S}-{str(S + 1)[2:]}"])

        act = np.array([o["act"] for o in out]); w = np.array([o["w"] for o in out], float)
        methods = [("Bayesian model", "model", "This site: hierarchical model, aging, drift, team effects"),
                   ("Marcel-style weighted average", "marcel", "Last 3 seasons weighted 3/2/1, plus 3,000 shots of league average"),
                   ("Career average", "career", "Everything he's done so far, unregressed"),
                   ("Last season", "last", "Assume he repeats his most recent season"),
                   ("Everyone is average", "avg", "Predict zero for every goalie")]
        res = []
        for name, k, desc in methods:
            pr = np.array([o[k] for o in out])
            res.append({"name": name, "rmse": wrmse(pr, act, w), "corr": wcorr(pr, act, w) if pr.std() > 0 else 0.0,
                        "desc": desc})
            log(f"  {name:32s} RMSE {res[-1]['rmse']:.3f}  corr {res[-1]['corr']:.2f}")
        cov = float(np.mean([o["inside"] for o in out]))
        log(f"  80% predictive coverage: {cov:.0%}  (n={len(out)}, {sum(o['new'] for o in out)} newcomers)")
        bt = {"train_through": train_through, "test_seasons": tests,
              "test_label": " and ".join(f"{s}-{str(s + 1)[2:]}" for s in tests), "n": len(out),
              "min_shots": min_shots, "methods": res, "coverage80": cov, "scatter": scatter,
              "diagnostics": {k: diag[k] for k in ("max_rhat", "min_ess_bulk", "divergences")}}
        ModelRun.objects.filter(label="backtest").update(is_current=False)
        ModelRun.objects.create(label="backtest", last_season=train_through, summary=diag, backtest=bt)
        self.stdout.write(self.style.SUCCESS("backtest saved"))
