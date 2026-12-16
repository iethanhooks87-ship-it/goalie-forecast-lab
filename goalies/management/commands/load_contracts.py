"""python manage.py load_contracts [path]  -> load cap hits from data/contracts.json (edit that file to update)."""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from goalies.models import Contract, Goalie
from goalies.sources.load import norm_name


class Command(BaseCommand):
    help = "Load contract data (cap hit, term, assumed workload) from a JSON file."

    def add_arguments(self, p):
        p.add_argument("path", nargs="?", default=str(Path(settings.DATA_DIR) / "contracts.json"))

    def handle(self, path, **kw):
        data = json.loads(Path(path).read_text())
        by_name = {norm_name(g.name): g for g in Goalie.objects.all()}
        if not by_name:
            raise CommandError("No goalies in the database yet. Run `python manage.py fetch_data` first.")
        n = 0
        for c in data["contracts"]:
            g = by_name.get(norm_name(c["name"]))
            if not g:
                self.stderr.write(f"  no goalie named {c['name']}")
                continue
            Contract.objects.update_or_create(goalie=g, defaults=dict(
                cap_hit_m=c["cap_hit_m"], end_season=c["end_season"], role_shots=c.get("role_shots", 1500),
                next_deal=c.get("next_deal", ""), next_cap_hit_m=c.get("next_cap_hit_m"),
                next_end_season=c.get("next_end_season"), source_note=data.get("note", "")))
            n += 1
        self.stdout.write(self.style.SUCCESS(f"loaded {n} contracts"))
