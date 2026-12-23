from django.core.management.base import BaseCommand

from core.db import use_db


class Command(BaseCommand):
    help = "Adds the roles, permissions, rules, templates and automation that every installation needs, in both databases. Safe to repeat."

    def handle(self, *args, **options):
        from seed.system import run

        for alias in ("default", "practice"):
            with use_db(alias):
                run()
            self.stdout.write(f"Set up {alias}.")
        from core.models import User
        from core.views_auth import first_code

        if not User.objects.exists():
            self.stdout.write(f"\nSetup code: {first_code()}\nOpen the website and type this code to create the first account or to load demo data.")
