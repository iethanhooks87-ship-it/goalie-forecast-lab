"""python manage.py fit_model  -> fit the Bayesian model on all data and publish results to the site."""
import time

from django.core.management.base import BaseCommand

from goalies.modeling import pipeline


class Command(BaseCommand):
    help = "Fit the hierarchical Bayesian goalie model (MCMC) and store estimates + forecasts."

    def add_arguments(self, p):
        p.add_argument("--draws", type=int)
        p.add_argument("--tune", type=int)
        p.add_argument("--chains", type=int)
        p.add_argument("--quick", action="store_true", help="Short run for testing (not for real use)")

    def handle(self, draws, tune, chains, quick, **kw):
        if quick:
            draws, tune, chains = 150, 150, 2
        t = time.time()
        self.stdout.write("Fitting (this takes a few minutes) ...")
        D, idata = pipeline.fit_run(log=self.stdout.write, draws=draws, tune=tune, chains=chains)
        self.stdout.write(f"  sampled in {(time.time() - t) / 60:.1f} min")
        run = pipeline.save_run(D, idata, log=self.stdout.write)
        if run.summary["max_rhat"] > 1.01 or run.summary["min_ess_bulk"] < 400:
            self.stderr.write(self.style.ERROR(
                "  WARNING: sampler did not converge (see diagnostics above). Rerun before publishing."))
        self.stdout.write(self.style.SUCCESS("done"))
