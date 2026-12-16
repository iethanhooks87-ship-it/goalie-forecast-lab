from django.contrib import admin

from .models import (Contract, EvolvingHockeySeason, Goalie, GoalieSeason, GoalieSummary, HockeyRefSeason,
                     ModelRun, TalentEstimate, TeamSeasonEffect)


@admin.register(Goalie)
class GoalieAdmin(admin.ModelAdmin):
    list_display = ("name", "nhl_id", "current_team", "birth_date", "draft_overall", "is_active")
    search_fields = ("name",)
    list_filter = ("is_active", "catches")


@admin.register(Contract)
class ContractAdmin(admin.ModelAdmin):
    list_display = ("goalie", "cap_hit_m", "end_season", "role_shots", "next_deal")
    autocomplete_fields = ("goalie",)


@admin.register(GoalieSeason)
class GoalieSeasonAdmin(admin.ModelAdmin):
    list_display = ("goalie", "season", "team", "games_played", "shots_on_goal", "xga", "ga")
    list_filter = ("season",)
    search_fields = ("goalie__name",)


@admin.register(ModelRun)
class ModelRunAdmin(admin.ModelAdmin):
    list_display = ("id", "label", "created", "last_season", "is_current")


for m in (HockeyRefSeason, EvolvingHockeySeason, TalentEstimate, GoalieSummary, TeamSeasonEffect):
    admin.site.register(m)
