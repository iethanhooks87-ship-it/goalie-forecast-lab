from django.urls import path

from . import views

urlpatterns = [
    path("", views.leaderboard, name="leaderboard"),
    path("goalie/<int:nhl_id>/", views.goalie_detail, name="goalie"),
    path("compare/", views.compare, name="compare"),
    path("simulator/", views.simulator, name="simulator"),
    path("teams/", views.teams, name="teams"),
    path("model/", views.model_page, name="model"),
    path("guide/", views.guide, name="guide"),
    path("about/", views.about, name="about"),
    path("api/goalie/<int:nhl_id>/", views.api_goalie, name="api_goalie"),
    path("api/outlook/", views.api_outlook, name="api_outlook"),
    path("api/h2h/", views.api_h2h, name="api_h2h"),
]
