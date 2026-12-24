import os
import secrets

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.db import use_db
from core.notify import inside_only


class Command(BaseCommand):
    help = "Loads an invented company group with a year of data. Does nothing if there are already employees."

    def add_arguments(self, parser):
        parser.add_argument("--size", type=int, default=300, help="Number of employees. Use 2000 to test speed.")
        parser.add_argument("--practice", action="store_true", help="Fill the practice database instead of the live one.")
        parser.add_argument("--password", help="Password for the demo accounts. Otherwise DEMO_PASSWORD, or a random one that is printed.")
        parser.add_argument("--jobs", type=int, default=3)

    def handle(self, *args, **o):
        from seed import demo, system
        from seed.live import keep_alive
        from workforce.engine import calculate
        from workforce.models import Punch

        quiet = o["verbosity"] == 0
        password = o["password"] or os.environ.get("DEMO_PASSWORD") or secrets.token_hex(6)
        # Invented people must not get real mail. Switched back afterwards, because the background worker runs this too and goes on working.
        before = inside_only.set(True)
        try:
            with use_db("practice" if o["practice"] else "default"):
                system.run()
                d = demo.run(max(60, o["size"]), None if o["practice"] else password, o["practice"], (lambda x: None) if quiet else self.stdout.write, o["jobs"])
        finally:
            inside_only.reset(before)
        if settings.DEMO_MODE and not o["practice"]:
            if d:  # the person giving the demo makes the first punch of the day
                Punch.objects.filter(employee__user=d.users["employee"], at__gte=timezone.localtime(timezone=timezone.get_fixed_timezone(330)).replace(hour=0, minute=0)).delete()
                calculate([d.users["employee"].employee_id], d.today, d.today)
            keep_alive()
        if d and not o["practice"] and not quiet:
            self.stdout.write(f"\nPassword for every demo account: {password}")
            for key, u in d.users.items():
                self.stdout.write(f"  {u.username:22} {demo.ROLES[key]}")
