"""python manage.py import_evolving_hockey path/to/export.csv [more.csv ...]

Evolving Hockey's goalie tables (GAR, GSAx) sit behind a login, so they can't be pulled
automatically. Use the "Download" button on their Goalie GAR or Goalie Standard page and point this
command at the CSV. Column names are matched loosely, so either table works.
"""
import re

import pandas as pd
from django.core.management.base import BaseCommand

from goalies.models import EvolvingHockeySeason, Goalie
from goalies.sources.load import norm_name

ALIASES = {
    "name": ["player", "name", "goalie"],
    "season": ["season"],
    "api_id": ["api_id", "player_id", "nhl_id"],
    "gp": ["gp", "games"],
    "toi": ["toi", "toi_all"],
    "gsax": ["gsax", "gsax_all", "gsax_total"],
    "gar": ["gar", "gar_total"],
    "war": ["war"],
}


def pick(cols, keys):
    low = {c.lower().replace(" ", "_"): c for c in cols}
    for k in keys:
        if k in low:
            return low[k]
    return None


def parse_season(v):
    s = re.sub(r"\D", "", str(v))
    if len(s) == 8:        # 20232024
        return int(s[:4])
    if len(s) == 4:        # 2024 = 2023-24 in EH's short form? assume start year if <= current
        return int(s) - 1 if "-" not in str(v) else int(s)
    if len(s) == 6:        # 2023-24 -> 202324
        return int(s[:4])
    raise ValueError(v)


class Command(BaseCommand):
    help = "Import Evolving Hockey goalie CSV exports (GAR / GSAx) for side-by-side comparison."

    def add_arguments(self, p):
        p.add_argument("paths", nargs="+")

    def handle(self, paths, **kw):
        by_name = {norm_name(g.name): g for g in Goalie.objects.all()}
        by_id = {g.nhl_id: g for g in Goalie.objects.all()}
        n = miss = 0
        for path in paths:
            df = pd.read_csv(path)
            col = {k: pick(df.columns, v) for k, v in ALIASES.items()}
            if not col["season"] or not (col["name"] or col["api_id"]):
                self.stderr.write(f"{path}: needs a Season column and a Player or API_ID column")
                continue
            for _, r in df.iterrows():
                g = None
                if col["api_id"] and pd.notna(r[col["api_id"]]):
                    g = by_id.get(int(r[col["api_id"]]))
                if g is None and col["name"]:
                    g = by_name.get(norm_name(str(r[col["name"]])))
                if g is None:
                    miss += 1
                    continue
                val = lambda k: (float(r[col[k]]) if col[k] and pd.notna(r[col[k]]) else None)
                known = {c for c in col.values() if c}
                EvolvingHockeySeason.objects.update_or_create(
                    goalie=g, season=parse_season(r[col["season"]]),
                    defaults=dict(gp=int(val("gp")) if val("gp") is not None else None, toi=val("toi"),
                                  gsax=val("gsax"), gar=val("gar"), war=val("war"),
                                  extra={c: (None if pd.isna(r[c]) else r[c]) for c in df.columns
                                         if c not in known and isinstance(r[c], (int, float))}))
                n += 1
        self.stdout.write(self.style.SUCCESS(f"imported {n} rows ({miss} unmatched names)"))
