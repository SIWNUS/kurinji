import os
import secrets

from django.conf import settings
from django.core.management.base import BaseCommand

from core.db import use_db


class Command(BaseCommand):
    help = "Loads an invented company group with a year of data. Does nothing if there are already employees."

    def add_arguments(self, parser):
        parser.add_argument("--size", type=int, default=300, help="Number of employees. Use 2000 to test speed.")
        parser.add_argument("--practice", action="store_true", help="Fill the practice database instead of the live one.")
        parser.add_argument("--password", help="Password for the demo accounts. Otherwise DEMO_PASSWORD, or a random one that is printed.")
        parser.add_argument("--jobs", type=int, default=3)

    def handle(self, *args, **o):
        from seed import demo, system

        quiet = o["verbosity"] == 0
        settings.EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"  # invented people must not get real mail
        password = o["password"] or os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(9)
        with use_db("practice" if o["practice"] else "default"):
            system.run()
            d = demo.run(max(60, o["size"]), None if o["practice"] else password, o["practice"], (lambda x: None) if quiet else self.stdout.write, o["jobs"])
        if d and not o["practice"] and not quiet:
            self.stdout.write(f"\nPassword for every demo account: {password}")
            for key, u in d.users.items():
                self.stdout.write(f"  {u.username:22} {demo.ROLES[key]}")
