"""Looks up statutory values by date and place. There are no rates in code: a missing rule is an error."""
import datetime

from core.errors import Problem

from .models import StatutoryRule


class Rules:
    def __init__(self):
        self.rows = {}
        for r in StatutoryRule.objects.order_by("-start", "-id"):
            self.rows.setdefault(r.key, []).append(r)

    def find(self, key, date, places=("",)):
        for place in places:
            for r in self.rows.get(key, []):
                if r.jurisdiction.lower() == place.lower() and r.start <= date and (r.end is None or r.end >= date):
                    return r.value
        return None

    def get(self, key, date):
        v = self.find(key, date)
        if v is None:
            raise Problem(f"No statutory rule “{key}” covers {date:%d %b %Y}. Add it under Statutory rules, with its source.")
        return v

    def change_dates(self, key, start, end):
        """Dates inside a period on which a rule changes, so that the period can be split."""
        return sorted({r.start for r in self.rows.get(key, []) if not r.jurisdiction and start < r.start <= end})

    def spans(self, key, start, end):
        cuts = [start, *self.change_dates(key, start, end), end + datetime.timedelta(days=1)]
        return [(a, b - datetime.timedelta(days=1), self.get(key, a)) for a, b in zip(cuts, cuts[1:])]


def places(site):
    state = site.state.code
    return ([f"{state}/{site.local_body}"] if site.local_body else []) + [state]


def places_for_tax(site):
    """Professional tax: the local body's slab where one exists, else the state's."""
    return places(site)
