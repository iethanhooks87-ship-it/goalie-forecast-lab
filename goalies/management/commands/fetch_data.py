"""python manage.py fetch_data  -> download (cached) + load everything into the database."""
from django.core.management.base import BaseCommand

from goalies.models import Goalie
from goalies.sources import fetch, load


class Command(BaseCommand):
    help = "Download MoneyPuck, Hockey Reference and NHL bio data, then load it."

    def add_arguments(self, p):
        p.add_argument("--first", type=int, default=2008)
        p.add_argument("--last", type=int, default=load.current_season())
        p.add_argument("--refresh-current", action="store_true",
                       help="Re-download the in-progress season (use for weekly updates)")
        p.add_argument("--skip-hockeyref", action="store_true")

    def handle(self, first, last, refresh_current, skip_hockeyref, **kw):
        log = self.stdout.write
        refresh = last if refresh_current else None
        log("MoneyPuck ...")
        fetch.fetch_moneypuck(first, last, refresh, log)
        load.load_moneypuck(log)
        log("NHL bios ...")
        fetch.fetch_nhl_bios(Goalie.objects.values_list("nhl_id", flat=True), log)
        load.load_bios(log)
        if not skip_hockeyref:
            log("Hockey Reference (slow on purpose: 4 s between pages) ...")
            fetch.fetch_hockeyref(first, last, refresh, log)
            load.load_hockeyref(log)
        self.stdout.write(self.style.SUCCESS("done"))
