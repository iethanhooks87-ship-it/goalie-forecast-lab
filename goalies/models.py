"""Database tables.

Three kinds of data live here:
  1. Raw facts pulled from the sources (Goalie, GoalieSeason, HockeyRefSeason, EvolvingHockeySeason).
  2. Hand-entered contract info (Contract).
  3. Outputs of the Bayesian model (ModelRun, TalentEstimate, ForecastDraws, TeamSeasonEffect).
"""
from django.db import models


class Goalie(models.Model):
    # NHL player id (MoneyPuck uses the same id as the NHL API)
    nhl_id = models.IntegerField(primary_key=True)
    name = models.CharField(max_length=80, db_index=True)
    birth_date = models.DateField(null=True, blank=True)
    height_in = models.IntegerField(null=True, blank=True)
    weight_lb = models.IntegerField(null=True, blank=True)
    catches = models.CharField(max_length=1, blank=True)
    draft_year = models.IntegerField(null=True, blank=True)
    draft_overall = models.IntegerField(null=True, blank=True)  # null = undrafted
    current_team = models.CharField(max_length=3, blank=True)
    is_active = models.BooleanField(default=False)
    headshot = models.URLField(blank=True)
    hockeyref_id = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def age_on(self, season_start_year):
        """Age on Feb 1 of the season (mid-season), the usual hockey convention."""
        if not self.birth_date:
            return None
        import datetime as dt
        ref = dt.date(season_start_year + 1, 2, 1)
        b = self.birth_date
        return ref.year - b.year - ((ref.month, ref.day) < (b.month, b.day))


class GoalieSeason(models.Model):
    """One goalie, one regular season, from MoneyPuck. `season` = start year (2025 = 2025-26)."""
    goalie = models.ForeignKey(Goalie, on_delete=models.CASCADE, related_name="seasons")
    season = models.IntegerField(db_index=True)
    team = models.CharField(max_length=3)
    games_played = models.IntegerField()
    toi_min = models.FloatField()
    # all situations
    xga = models.FloatField()
    ga = models.IntegerField()
    unblocked = models.IntegerField()
    shots_on_goal = models.IntegerField()
    flurry_xga = models.FloatField(null=True)
    low_xga = models.FloatField()
    med_xga = models.FloatField()
    high_xga = models.FloatField()
    low_ga = models.IntegerField()
    med_ga = models.IntegerField()
    high_ga = models.IntegerField()
    low_shots = models.IntegerField()
    med_shots = models.IntegerField()
    high_shots = models.IntegerField()
    x_rebounds = models.FloatField()
    rebounds = models.IntegerField()
    x_freeze = models.FloatField()
    freeze = models.IntegerField()
    # 5-on-5
    ev_xga = models.FloatField(null=True)
    ev_ga = models.IntegerField(null=True)
    ev_sog = models.IntegerField(null=True)
    ev_toi_min = models.FloatField(null=True)
    # penalty kill (4-on-5)
    pk_xga = models.FloatField(null=True)
    pk_ga = models.IntegerField(null=True)
    in_progress = models.BooleanField(default=False)

    class Meta:
        unique_together = ("goalie", "season")
        ordering = ["goalie", "season"]

    @property
    def gsax(self):
        return self.xga - self.ga

    @property
    def sv_pct(self):
        return 1 - self.ga / self.shots_on_goal if self.shots_on_goal else None

    @property
    def gsax_per_100(self):
        """Goals saved above expected per 100 shots on goal = save-% points above expected."""
        return 100 * self.gsax / self.shots_on_goal if self.shots_on_goal else None


class HockeyRefSeason(models.Model):
    """Traditional box-score stats from Hockey Reference (one row per goalie-season, all teams combined)."""
    goalie = models.ForeignKey(Goalie, on_delete=models.CASCADE, related_name="hr_seasons", null=True)
    hr_name = models.CharField(max_length=80)
    season = models.IntegerField(db_index=True)
    team = models.CharField(max_length=5)
    age = models.IntegerField(null=True)
    gp = models.IntegerField(null=True)
    gs = models.IntegerField(null=True)
    wins = models.IntegerField(null=True)
    losses = models.IntegerField(null=True)
    otl = models.IntegerField(null=True)
    ga = models.IntegerField(null=True)
    sa = models.IntegerField(null=True)
    saves = models.IntegerField(null=True)
    sv_pct = models.FloatField(null=True)
    gaa = models.FloatField(null=True)
    shutouts = models.IntegerField(null=True)
    gps = models.FloatField(null=True)
    minutes = models.IntegerField(null=True)
    quality_starts = models.IntegerField(null=True)
    qs_pct = models.FloatField(null=True)
    really_bad_starts = models.IntegerField(null=True)
    ga_pct_minus = models.IntegerField(null=True)
    gsaa = models.FloatField(null=True)
    gaa_adj = models.FloatField(null=True)

    class Meta:
        unique_together = ("hr_name", "season")


class EvolvingHockeySeason(models.Model):
    """Imported from a CSV you export from Evolving Hockey (their data needs a login)."""
    goalie = models.ForeignKey(Goalie, on_delete=models.CASCADE, related_name="eh_seasons")
    season = models.IntegerField()
    gp = models.IntegerField(null=True)
    toi = models.FloatField(null=True)
    gsax = models.FloatField(null=True)
    gar = models.FloatField(null=True)
    war = models.FloatField(null=True)
    extra = models.JSONField(default=dict)

    class Meta:
        unique_together = ("goalie", "season")


class Contract(models.Model):
    goalie = models.OneToOneField(Goalie, on_delete=models.CASCADE, related_name="contract")
    cap_hit_m = models.FloatField()
    end_season = models.IntegerField(help_text="Start year of the last season, e.g. 2029 = 2029-30")
    next_deal = models.CharField(max_length=120, blank=True)
    next_cap_hit_m = models.FloatField(null=True, blank=True)
    next_end_season = models.IntegerField(null=True, blank=True)
    role_shots = models.IntegerField(default=1500, help_text="Assumed shots on goal per season")
    source_note = models.CharField(max_length=200, blank=True)

    def seasons_remaining(self, from_season):
        last = self.next_end_season or self.end_season
        return [s for s in range(from_season, last + 1)]

    def cap_hit_for(self, season):
        if season <= self.end_season:
            return self.cap_hit_m
        if self.next_cap_hit_m and self.next_end_season and season <= self.next_end_season:
            return self.next_cap_hit_m
        return None


class ModelRun(models.Model):
    created = models.DateTimeField(auto_now_add=True)
    label = models.CharField(max_length=60, default="main")
    last_season = models.IntegerField()
    is_current = models.BooleanField(default=True)
    summary = models.JSONField(default=dict)       # population parameters, convergence diagnostics
    age_curve = models.JSONField(default=list)     # [[age, mean, lo, hi], ...]
    league = models.JSONField(default=dict)        # league constants used to convert units
    backtest = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created"]

    @classmethod
    def current(cls):
        return cls.objects.filter(is_current=True, label="main").first()


class TalentEstimate(models.Model):
    """Model estimate of a goalie's true talent in one season, in save-% points vs a league-average goalie.

    kind: 'past' = season with data, 'forecast' = future season (no data yet).
    """
    run = models.ForeignKey(ModelRun, on_delete=models.CASCADE, related_name="estimates")
    goalie = models.ForeignKey(Goalie, on_delete=models.CASCADE, related_name="estimates")
    season = models.IntegerField()
    kind = models.CharField(max_length=10)
    age = models.IntegerField(null=True)
    mean = models.FloatField()
    lo80 = models.FloatField()
    hi80 = models.FloatField()
    lo95 = models.FloatField()
    hi95 = models.FloatField()
    p_above_avg = models.FloatField()
    p_elite = models.FloatField(help_text="Chance talent is at least +0.5 points")

    class Meta:
        unique_together = ("run", "goalie", "season")
        ordering = ["season"]


class GoalieSummary(models.Model):
    """One row per goalie per run, for the leaderboard (keeps list pages fast)."""
    run = models.ForeignKey(ModelRun, on_delete=models.CASCADE, related_name="summaries")
    goalie = models.ForeignKey(Goalie, on_delete=models.CASCADE, related_name="summaries")
    now_mean = models.FloatField()
    now_lo80 = models.FloatField()
    now_hi80 = models.FloatField()
    next_mean = models.FloatField()
    next_lo80 = models.FloatField()
    next_hi80 = models.FloatField()
    career_shots = models.IntegerField()
    career_gsax = models.FloatField()
    last_team = models.CharField(max_length=3)
    last_season = models.IntegerField()
    rebound_effect = models.FloatField(null=True)   # % fewer rebounds than expected (+ = better)
    rebound_lo80 = models.FloatField(null=True)
    rebound_hi80 = models.FloatField(null=True)
    danger_tilt = models.JSONField(default=dict)    # low/med/high relative skill
    war = models.JSONField(default=dict, blank=True)

    class Meta:
        unique_together = ("run", "goalie")


class ForecastDraws(models.Model):
    """Posterior draws of talent (log-scale) for current + future seasons, for the simulator."""
    run = models.ForeignKey(ModelRun, on_delete=models.CASCADE, related_name="draws")
    goalie = models.ForeignKey(Goalie, on_delete=models.CASCADE, related_name="draws")
    seasons = models.JSONField()   # [2026, 2027, ...]
    theta = models.JSONField()     # list per season of N draws (rounded)

    class Meta:
        unique_together = ("run", "goalie")


class TeamSeasonEffect(models.Model):
    run = models.ForeignKey(ModelRun, on_delete=models.CASCADE, related_name="team_effects")
    team = models.CharField(max_length=3)
    season = models.IntegerField()
    mean = models.FloatField()   # save-% points the team adds to its goalies (+ = helps goalies)
    lo80 = models.FloatField()
    hi80 = models.FloatField()
    shots = models.IntegerField()

    class Meta:
        unique_together = ("run", "team", "season")
