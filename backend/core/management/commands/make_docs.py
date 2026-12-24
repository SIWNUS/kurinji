"""Writes the reference documents from the code itself, so that they cannot fall behind it. Run after changing models, permissions, rules or help."""
import json
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import models

from core import access, menus
from core.fields import EncryptedField
from core.resources import REGISTRY
from seed import guides, rules, story, system

OUR = [a for a in apps.get_app_configs() if a.path.startswith(str(settings.BASE_DIR))]
MADE = "<!-- Made by `python manage.py make_docs`. Change the code, not this file. -->\n\n"
WHO = {k: (n, d) for k, n, d, *_ in access.ROLES}
SCOPE = {"own": "own", "direct": "direct", "department": "department", "team": "team", "site": "site", "scope": "assigned", "all": "all"}


def cell(v):
    return str(v).replace("|", "\\|").replace("\n", " ")


def table(heads, rows):
    return "\n".join(["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads), *("| " + " | ".join(map(cell, r)) + " |" for r in rows)]) + "\n"


def kind(f):
    if isinstance(f, EncryptedField):
        return "encrypted text"
    if f.is_relation:
        return f"link to {f.related_model.__name__}" if not f.many_to_many else f"list of {f.related_model.__name__}"
    if isinstance(f, models.DecimalField):
        return f"decimal ({f.max_digits},{f.decimal_places})"
    name = f.get_internal_type().replace("Field", "")
    return f"{name.lower()}{f' ({f.max_length})' if f.max_length else ''}"


class Command(BaseCommand):
    help = "Writes the data dictionary, permission matrix, user guides and rule lists into docs/."

    def handle(self, *args, **options):
        self.root = Path(settings.BASE_DIR).parent / "docs"
        (self.root / "user-guides").mkdir(parents=True, exist_ok=True)
        self.dictionary()
        self.matrix()
        self.approvals()
        self.menu_map()
        self.user_guides()
        self.rules()
        self.demo()
        self.stdout.write("Written.")

    def save(self, name, text):
        (self.root / name).write_text(text.rstrip() + "\n")

    def dictionary(self):
        out = ["# Data dictionary\n", MADE, "Every table has `id`; almost all have `created_at`, `updated_at` and `created_by`, left out below. Times are stored in UTC. Money is an exact decimal. "
               "“Encrypted” columns can only be read with `FIELD_ENCRYPTION_KEYS`. One diagram per part of the system; a box from another part shows only its name.\n"]
        for app in OUR:
            ms = [m for m in app.get_models() if m._meta.app_label == app.label]
            if not ms:
                continue
            out.append(f"## {app.verbose_name}\n\n```mermaid\nerDiagram")
            for m in ms:
                for f in m._meta.fields:
                    if f.is_relation and f.related_model and f.name != "created_by":
                        out.append(f"  {f.related_model.__name__} {'|o' if f.null else '||'}--{'o|' if f.one_to_one else 'o{'} {m.__name__} : {f.name}")
            out.append("```\n")
            for m in ms:
                r = next((r for r in REGISTRY.values() if r.model is m), None)
                doc = "" if (m.__doc__ or "").startswith(f"{m.__name__}(") else " ".join((m.__doc__ or "").split())
                out.append(f"### {m.__name__}\n\nTable `{m._meta.db_table}`{f', address `/api/r/{r.key}/`' if r else ''}. {doc}\n")
                rows = []
                for f in [*m._meta.fields, *m._meta.many_to_many]:
                    if f.name in ("id", "created_at", "updated_at", "created_by"):
                        continue
                    notes = [str(f.help_text)] if f.help_text else []
                    if f.choices:
                        notes.append("One of: " + ", ".join(str(k) for k, _ in f.flatchoices if k != "")[:300])
                    rows.append([f"`{f.name}`", kind(f), "" if f.null or f.blank or f.has_default() else "yes", " ".join(notes)])
                out.append(table(["Field", "Type", "Required", "Notes"], rows))
        self.save("DATA_DICTIONARY.md", "\n".join(out))

    def matrix(self):
        letters = {v: k for k, v in access.ACTIONS.items()}
        out = ["# Permission matrix\n", MADE, "These are the starting permissions. An administrator changes them under Permissions; the server checks every request against the current ones.\n",
               "**Actions:** " + ", ".join(f"{k} {v}" for k, v in access.ACTIONS.items()) + ".\n",
               "**Reach:** own = own records; direct = only people who report straight to them; department = the departments they head; team = direct and indirect reports; site = assigned sites; assigned = assigned companies and sites; all = the whole group.\n",
               table(["Role", "What it is for"], [[n, d] for n, d in WHO.values()])]
        by: dict = {k: {} for k in WHO}
        grants = {r.key: r.grants for r in REGISTRY.values()} | {k: p["grants"] for k, p in access.PSEUDO.items()}
        for res, per in grants.items():
            for k in WHO:
                for action, scope in access.parse(per.get(k, "")):
                    by[k].setdefault(res, {}).setdefault(scope, []).append(letters[action])
        modules = {}
        for r in REGISTRY.values():
            modules.setdefault(r.module, []).append(r)
        for mod, rs in sorted(modules.items(), key=lambda x: str(x[0])):
            out.append(f"## {mod}\n")
            out.append(table(["Records", *(n for n, _ in WHO.values())],
                             [[r.label_plural, *("; ".join(f"{''.join(a)} {SCOPE[s]}" for s, a in by[k].get(r.key, {}).items()) or "–" for k in WHO)] for r in rs]))
        out.append("## Functions and sensitive fields\n\nA field marked as sensitive is hidden from anybody without its class, also in exports, reports, search and the assistant.\n")
        out.append(table(["Function or class", *(n for n, _ in WHO.values())],
                         [[p["label"], *("; ".join(f"{''.join(a)} {SCOPE[s]}" for s, a in by[k].get(key, {}).items()) or "–" for k in WHO)] for key, p in access.PSEUDO.items()]))
        self.save("PERMISSION_MATRIX.md", "\n".join(out))

    def approvals(self):
        """One row for each kind of request, from the same list that a new installation gets."""
        sign = {"eq": "is", "gt": "above", "gte": "at least", "lt": "below", "lte": "at most"}

        def who(kind, role, when):
            name = WHO[role][0] if kind == "role" else {"manager": "Manager", "manager2": "Manager's manager", "department_head": "Department head"}[kind]
            for x in when:
                name += f", only if {x['field'].split('.')[-1].replace('_', ' ')} {sign[x['op']]} {'yes' if x['value'] is True else x['value']}"
            return name

        most = max(len(steps) for *_, steps in system.WORKFLOWS)
        rows = []
        for _, name, conditions, steps in system.WORKFLOWS:
            cells = [f"{who(*to, when)} ({hours} h)" for _, to, hours, when in steps]
            only = "; ".join(f"{x['field'].split('.')[-1].replace('_', ' ')} {sign[x['op']]} {'yes' if x['value'] is True else x['value']}" for x in conditions)
            rows.append([f"{name} ({only})" if only else name, *cells, *["–"] * (most - len(cells))])
        self.save("APPROVAL_MATRIX.md", "\n".join([
            "# Approval matrix\n", MADE,
            "These are the starting rules. The HR head and the system administrator change them under **Approval flows**: steps, approvers, amounts, time limits, and separate rules for one company. A change applies to new requests.\n",
            "Steps run from left to right. The hours are the time limit of the step.\n",
            table(["Request", *(f"Step {i}" for i in range(1, most + 1))], rows),
            "## Rules for every request\n",
            "- Nobody approves their own request. It goes to their manager or the HR head instead.\n- An approver who has left is replaced by the next person above.\n- When an approver is on leave, their manager can also act, unless the approver named a delegate.\n"
            "- After the time limit, the HR head can also act on steps of other roles. On any other step, the approver's own manager can.\n- An approver can approve, return or reject. Every decision is kept with name, time and comment.\n",
            "## Approvals with a second person\n",
            table(["Record", "Prepared by", "Approved by", "Rule"], [
                ["Payroll run", f"{WHO['payroll'][0]} or {WHO['hr_head'][0]}", f"{WHO['payroll'][0]} or {WHO['hr_head'][0]}", "Never the person who prepared it"],
                ["Final settlement", f"{WHO['payroll'][0]} or {WHO['hr_head'][0]}", f"{WHO['payroll'][0]} or {WHO['hr_head'][0]}", "Never the person who prepared it"],
                ["Appraisal", "Manager", WHO["hr_head"][0], "After the reviews and calibration"]])]))

    def demo(self):
        """The part of docs/DEMO.md between the two marks. The rest of that file is written by hand."""
        path, a, b = self.root / "DEMO.md", "<!-- story -->\n", "<!-- end -->"
        text = path.read_text()
        rows = [(i, WHO[story.PEOPLE[who][0]][0], f"**{title}.** {say}", do) for i, (who, title, say, do, *_) in enumerate(story.STEPS, 1)]
        path.write_text(text[:text.index(a) + len(a)] + table(["", "You are", "Say", "Do"], rows) + text[text.index(b):])

    def sections(self, role):
        """The screens of one role as `Main group: subgroup`, in the order of the menu."""
        return [(s["section"] if s["section"] == g["name"] else f"{s['section']}: {g['name']}", [(i["label"], i["url"]) for i in g["items"]]) for s in menus.tree(role, menus.by_default(role)) for g in s["groups"]]

    def menu_map(self):
        """Every main group, subgroup and screen, with the roles that find it in their menu."""
        found: dict = {}
        for role in WHO:
            for s in menus.tree(role, menus.by_default(role)):
                for g in s["groups"]:
                    for i in g["items"]:
                        found.setdefault(s["section"], {}).setdefault(g["name"], {}).setdefault((i["url"], "Home" if i["url"] == "/" else i["label"]), []).append(WHO[role][0])
        order: dict = {s: [g for g, _ in groups] for s, _, groups in [*menus.TREE, *menus.EMPLOYEE, *menus.CANDIDATE][::-1]}
        rank = [s for s, *_ in menus.TREE]
        found = dict(sorted(found.items(), key=lambda x: rank.index(x[0]) if x[0] in rank else len(rank)))
        found = {s: dict(sorted(groups.items(), key=lambda x: order[s].index(x[0]) if x[0] in order[s] else len(order[s]))) for s, groups in found.items()}
        out = ["# Menus\n", MADE, "Main groups, their subgroups and screens. A person sees only the screens that their role can use; empty groups are left out. Everybody who works in the group also has “My own” with their own attendance, leave, pay and records.\n"]
        for section, groups in found.items():
            out.append(f"## {section}\n")
            out.append(table(["Subgroup", "Screen", "Who has it"], [[name if n == 0 else "", label, ", ".join(roles)] for name, items in groups.items() for n, ((_, label), roles) in enumerate(items.items())]))
        self.save("MENUS.md", "\n".join(out))

    def user_guides(self):
        index = []
        for role, (name, about) in WHO.items():
            out = [f"# Guide for: {name}\n", MADE, f"{about}\n", "The same help is on every screen under the question mark, where “Show me” points at the real buttons.\n"]
            if menus.SETUP.get(role):
                out.append("## First steps\n\n" + "\n".join(f"- {t[1]}" for t in menus.SETUP[role]) + "\n")
            mine = {g["screen"]: g for g in guides.GUIDES if not g["role"]} | {g["screen"]: g for g in guides.GUIDES if g["role"] == role}
            done = set()
            for heading, items in self.sections(role):
                out.append(f"## {heading}\n")
                for label, path in items:
                    screen = f"home/{role}" if path == "/" else path.split("?")[0].strip("/").removeprefix("r/")
                    g = mine.get(screen) or mine.get("r/" + screen)
                    out.append(f"### {label}\n")
                    if not g:
                        r = REGISTRY.get(screen)
                        out.append((r.description if r and getattr(r, "description", "") else f"Lists {r.label_plural.lower() if r else label.lower()} you have access to. Press a row to open it.") + "\n")
                    elif screen in done:
                        out.append(f"See “{g['title']}” above.\n")
                    else:
                        done.add(screen)
                        out.append(g["purpose"] + "\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(g["steps"], 1)) + "\n")
                        if g["mistakes"]:
                            out.append("**Good to know**\n\n" + "\n".join(f"- {x}" for x in g["mistakes"]) + "\n")
            self.save(f"user-guides/{role}.md", "\n".join(out))
            index.append([f"[{name}]({role}.md)", about])
        self.save("user-guides/README.md", "# User guides\n\n" + MADE + table(["Role", "What it is for"], index))

    def rules(self):
        out = ["# Statutory values to check\n", MADE, "Nothing here is written into program code. Payroll edits these under **Statutory rules**; a change starts a new row from its own date. "
               "Until a payroll professional has filled in “verified by”, every payroll run shows a warning.\n"]
        out.append(table(["Rule", "Where", "From", "To", "Value", "Source", "Note"],
                         [[k, j or "India", s, e or "", f"`{json.dumps(v)}`", src, note] for k, j, s, e, v, src, _, note in rules.RULES]))
        self.save("STATUTORY_VALUES.md", "\n".join(out))
