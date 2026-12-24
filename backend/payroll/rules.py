"""Looks up statutory values by date and place. There are no rates in code: a missing rule is an error."""
import datetime

from django.db.models import Q

from core.errors import Problem

from .models import StatutoryRule

# What each rule is, for the payment settings screen.
NAMES = {"pf.ceiling": ("Provident fund: highest wage counted", "Provident fund"), "pf.rates": ("Provident fund: percentages", "Provident fund"), "esi": ("ESI: wage limit and percentages", "ESI"), "wages.exclusion_limit": ("Allowances that may stay outside wages", "Wages"), "deductions.limit": ("Highest deduction from a month's pay, %", "Wages"),
         "overtime.hourly": ("Overtime: days and hours that make the hourly rate", "Wages"), "gratuity": ("Gratuity", "Leaving"), "bonus": ("Statutory bonus", "Wages"), "settlement.due": ("Final settlement: working days to pay it", "Leaving"), "due.days": ("Days on which payments to the authorities are due", "Dates and forms"),
         "forms": ("Names of the tax forms", "Dates and forms"), "tax.new": ("Income tax: new regime", "Income tax"), "tax.old": ("Income tax: old regime", "Income tax"), "pt": ("Professional tax", "State rules"), "lwf": ("Labour welfare fund", "State rules")}


class Rules:
    """The rows of the law, and for one company its own rows before them."""

    def __init__(self, company=None):
        self.rows = {}
        pk = getattr(company, "pk", company)
        rows = StatutoryRule.objects.filter(Q(company__isnull=True) | Q(company=pk)) if pk else StatutoryRule.objects.filter(company__isnull=True)
        for r in sorted(rows.order_by("-start", "-id"), key=lambda r: r.company_id is None):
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
        dates = {d for r in self.rows.get(key, []) if not r.jurisdiction for d in (r.start, r.end + datetime.timedelta(days=1) if r.end and r.company_id else None) if d and start < d <= end}
        return sorted(dates)

    def spans(self, key, start, end):
        cuts = [start, *self.change_dates(key, start, end), end + datetime.timedelta(days=1)]
        return [(a, b - datetime.timedelta(days=1), self.get(key, a)) for a, b in zip(cuts, cuts[1:])]


def places(site):
    state = site.state.code
    return ([f"{state}/{site.local_body}"] if site.local_body else []) + [state]


def places_for_tax(site):
    """Professional tax: the local body's slab where one exists, else the state's."""
    return places(site)
