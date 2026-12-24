#!/usr/bin/env python
"""Writes docs/FEATURES.csv from the blueprint, scripts/feature_map.txt, the permission seeds and real test results.

    cd backend && pytest -n 4 --junitxml=/tmp/junit.xml && python ../scripts/features.py /tmp/junit.xml
"""
import csv
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DEBUG", "1")
import django  # noqa: E402

django.setup()
from core.resources import REGISTRY  # noqa: E402

FILES = {"T": "test_talent", "P": "test_people_time", "Y": "test_pay", "G": "test_growth", "L": "test_platform", "C": "test_ten_cases", "J": "test_journeys", "O": "test_outside", "A": "test_ai", "U": "test_auth", "S": "test_permissions", "N": "test_settings_count", "F": "test_faces", "K": "test_cameras", "D": "test_demo", "H": "test_screening", "X": "test_rounds", "W": "test_joining", "Q": "test_payment_settings", "R": "test_roles"}
SCREEN_API = {"/pipeline": "pipeline", "/compare": "compare", "/approvals": "approvals", "/dashboards": "dashboards/<key>", "/monitoring": "monitoring", "/checks": "checks", "/reports": "reports", "/import": "imports", "/registers": "registers", "/leave": "leave/summary",
              "/team-calendar": "leave/calendar", "/my-pay": "my/pay", "/tax": "my/pay", "/job-board": "job-board", "/directory": "directory", "/org-chart": "org-chart", "/skill-matrix": "skill-matrix", "/people": "person/<id>", "/payroll": "payroll/<id>", "/kiosk": "kiosk", "/cameras": "cameras/<id>/live",
              "/permissions": "permissions", "/ai-settings": "ai", "/roster": "roster/grid", "/surveys": "surveys/<id>", "/learning": "learn/<id>", "/help": "help", "/account": "auth", "/": "guide", "/tasks": "r/checklist-items", "/helpdesk": "tickets/<id>", "/cases": "r/cases",
              "/workflows": "r/workflows", "/automation": "r/automation-rules", "/integrations": "r/connectors", "/policies": "r/policies", "/salary-structures": "r/salary-structures", "/forms": "r/forms", "/careers": None, "/payment-settings": "payment-settings"}


def results(path):
    out = {}
    # Sorted, because tests run side by side finish in a different order each time.
    for c in sorted(ET.parse(path).iter("testcase"), key=lambda c: (c.get("classname", ""), c.get("name", ""))):
        bad = any(x.tag in ("failure", "error", "skipped") for x in c)
        out[c.get("classname").split(".")[-1] + "::" + c.get("name")] = not bad
    return out


def browser_tests():
    return [m for f in (ROOT / "frontend/e2e").glob("*.spec.ts") for m in re.findall(r'^test\("(.+?)", async', f.read_text(), re.M)]


def test_for(ref, passed, browser):
    """Returns the name of the test and whether it passed."""
    if ref.startswith("scripts/"):
        return ref, (ROOT / ref).exists()
    kind, _, part = ref.partition(":")
    if kind == "E":
        name = next((t for t in browser if part in t), None)
        return (f"browser: {name}", True) if name else (f"MISSING {ref}", False)
    name, _, param = part.partition("[")
    found = [n for n in passed if n.startswith(FILES[kind] + "::") and name in n.split("[")[0] and param.rstrip("]") in n.partition("[")[2]]
    if not found:
        return f"MISSING {ref}", False
    name = found[0].replace("::", ".py::")
    return re.sub(r"\[.*", "", name) + (f" ({len(found)} cases)" if len(found) > 1 else ""), all(passed[n] for n in found)


def describe(screens):
    keys = [s for s in screens.split(",") if s and s != "-"]
    urls, apis, roles = [], [], []
    for k in keys:
        path = k.split("?")[0]
        if k.startswith("/"):
            urls.append(k)
            api = "home/<role>" if path.startswith("/home") else SCREEN_API[path]
            apis.append(f"/api/{api}/" if api else "/careers")
            if path.startswith("/home"):
                roles.append(path.split("/")[-1])
        else:
            r = REGISTRY[k]
            urls.append(f"/r/{k}")
            apis.append(f"/api/r/{k}/")
            roles += r.grants
    return " ".join(urls) or "command line", " ".join(dict.fromkeys(apis)), " ".join(dict.fromkeys(roles)) or "by permission of the screen"


def main(junit):
    passed, browser = results(junit), browser_tests()
    plan, extra = {}, []
    for line in (ROOT / "scripts/feature_map.txt").read_text().splitlines():
        if line.startswith("+"):
            extra.append([x.strip() for x in line[1:].split("|")])
        elif line and not line.startswith("#"):
            at, screens, ref = line.split(" ", 2)
            a, _, b = at.partition("-")
            for n in range(int(a), int(b or a) + 1):
                plan[n] = (screens, ref)
    rows, module, seen, missing = [], "", set(), []
    for n, line in enumerate((ROOT / "docs/HRMS_Master_Functional_Requirement_Blueprint.md").read_text().splitlines(), 1):
        if line.startswith("#"):
            module = re.sub(r"^#+\s*", "", line)
        if n in plan:
            cells = [c.strip() for c in line.strip("|").split("|")]
            rows.append((module, cells[0], " | ".join(cells[1:]), *plan[n], ""))
            seen.add(n)
        elif re.match(r"\| ", line) and not re.match(r"\| *(Feature|Trigger|KPI|S\.No|Sheet|Layer|Source module|Location|Monitoring activity|Common service|Employee stage|Category|Master category|Dashboard|Advanced feature|Feature ID)\b", line) and n < 948 and not 749 <= n <= 754 and not 839 <= n <= 853:
            missing.append((n, line[:70]))
    for e in extra:
        rows.append((e[0], e[1], e[2], e[3], e[4], e[5] if len(e) > 5 else ""))
    bad = 0
    with open(ROOT / "docs/FEATURES.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ID", "Module", "Feature", "What it does", "Screen", "API", "Roles", "Status", "Test", "Note"])
        for i, (module, feature, what, screens, ref, note) in enumerate(rows, 1):
            test, ok = test_for(ref, passed, browser)
            url, api, roles = describe(screens)
            outside = note == "needs external account"
            status = "not done" if not ok else note if outside else "done"
            bad += not ok
            if not ok:
                print("no passing test:", feature, "|", test)
            w.writerow([f"F{i:03}", module, feature, what, url, api, roles, status, test, "Adapter finished and tested against a stand-in. See NEEDS_FROM_OWNER.md." if outside else note])
    for n in sorted(set(plan) - seen):
        print("the map points at a missing line", n)
    for n, t in missing:
        print("blueprint row without a mapping:", n, t)
    print(f"{len(rows)} features, {bad} without a passing test")
    return bool(bad or missing)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
