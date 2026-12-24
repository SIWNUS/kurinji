"""Compares an application with the job, with the form, and with the links in the resume.

The software counts and advises. It never moves or rejects anybody: a person does that, with a reason.
"""
import re

from django.utils import timezone

from core.dates import DAY

from . import links as web
from .models import Application, Screening

OVER = ("hired", "rejected", "withdrawn")
WORDS_ONLY_MOST = 85  # without AI only words are compared, which is never proof of a full match
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
SPAN = re.compile(r"(?i)\b(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+)?((?:19|20)\d\d)\s*(?:-|–|—|to)\s*(?:(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+)?((?:19|20)\d\d)|(present|now|today|current|till date|date))")


def squash(t):
    return re.sub(r"[^\w+#]+", " ", str(t).lower()).strip()


def has(term, text):
    """Whole words only, so that “Java” is not found in “JavaScript”."""
    return bool(squash(term)) and f" {squash(term)} " in f" {text} "


# ---------------------------------------------------------------- the form against the resume


def dated_years(text):
    """Years covered by dates such as “Jan 2019 - Mar 2023”, with overlaps counted once."""
    today, rows = timezone.localdate(), []
    for a, y, b, z, now in SPAN.findall(text):
        start = int(y) * 12 + MONTHS.get(a.lower(), 1)
        end = today.year * 12 + today.month if now else int(z) * 12 + MONTHS.get(b.lower(), 12)
        if start <= end:
            rows.append((start, min(end, today.year * 12 + today.month)))
    total, reach = 0, 0
    for start, end in sorted(rows):
        start = max(start, reach)
        total, reach = total + max(0, end - start), max(reach, end)
    return round(total / 12, 1) if rows else None


def stated_years(text):
    from .resume import basic_facts

    v = basic_facts(text)["experience_years"]
    return float(v) if v else None


def differences(app):
    c, text = app.candidate, app.candidate.resume_text
    if not text:
        return []
    said = {"name": c.name, "email": c.email, "phone": c.phone, "experience_years": c.experience_years, **{k: v for k, v in app.answers.items() if v}}
    flat, out = squash(text), []

    def add(field, form, resume, level, note):
        out.append({"field": field, "form": str(form), "resume": str(resume), "level": level, "note": note})

    mails = {m.lower() for m in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]*\w", text)}
    phones = {re.sub(r"\D", "", p)[-10:] for p in re.findall(r"(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}", text)}
    phone = re.sub(r"\D", "", str(said["phone"]))[-10:]
    names = [n for n in squash(said["name"]).split() if len(n) > 2]
    name_ok = not names or any(has(n, squash(re.sub(r"\S+@\S+|https?://\S+", " ", text))) for n in names)
    mail_ok, phone_ok = str(said["email"]).lower() in mails, phone in phones
    if not name_ok and not mail_ok and not phone_ok:
        add("Person", said["name"], "Not in the resume", "serious", "Neither the name, the email nor the phone number is in the resume. It may belong to somebody else.")
    else:
        if not name_ok:
            add("Name", said["name"], "Not found", "minor", "The name on the form is not in the resume.")
        if mails and not mail_ok:
            add("Email", said["email"], ", ".join(sorted(mails)[:2]), "minor", "The resume shows another email address.")
        if phones and phone and not phone_ok:
            add("Phone", said["phone"], ", ".join(sorted(phones)[:2]), "minor", "The resume shows another phone number.")
    if said["experience_years"] not in (None, ""):
        years, stated, dated = float(said["experience_years"]), stated_years(text), dated_years(text)
        if stated is not None and abs(years - stated) > 1:
            add("Experience", f"{years:g} years", f"{stated:g} years", "serious" if years - stated > 2 else "minor", "The form and the resume state different experience.")
        elif dated is not None and years - dated > 1.5:
            add("Experience", f"{years:g} years", f"{dated:g} years by the dates", "serious" if years - dated > 3 else "minor", "The dates in the resume do not add up to this.")
    missing = [s for s in map(str, c.skills) if not has(s, flat)]
    if missing:
        add("Skills", ", ".join(missing[:8]), "Not mentioned", "minor", "These skills are entered for the candidate but are not in the resume.")
    return out


# ---------------------------------------------------------------- the job against the resume


def requirements(app, user=None):
    """Returns (rows, who read it, note). Every row carries the words of the resume that support it."""
    from ai import features, service

    job, text, note = app.job, app.candidate.resume_text, ""
    if service.ready(user, "resume"):
        try:
            want = features.job_criteria(user, job)
            if want:
                rows = [{**w, **f} for w, f in zip(want, features.judge(user, app, want))]
                return [*rows, *years_row(app)], "ai", ""
        except service.AiProblem as e:
            note = f"AI could not read this one, so only words were compared: {e.message}"[:300]
    lines = [ln for ln in text.splitlines() if ln.strip()]
    rows = []
    for s in dict.fromkeys(str(s) for s in job.skills):
        at = [ln.strip() for ln in lines if has(s, squash(ln))]
        used = [ln for ln in at if ln.count(",") < 2 and not re.match(r"(?i)\s*(key |technical )?skills?\b", ln)]
        rows.append({"text": s, "must": True, "found": "yes" if used else "listed" if at else "no", "quote": (used or at or [""])[0][:200]})
    return [*rows, *years_row(app)], "words", note


def years_row(app):
    need = float(app.job.min_experience or 0)
    if not need:
        return []
    text = app.candidate.resume_text
    shown = [y for y in (stated_years(text), dated_years(text)) if y is not None]
    claimed = app.candidate.experience_years
    years = max(shown) if shown else float(claimed) if claimed is not None else None
    if years is None:
        return [{"text": f"{need:g} years of experience", "must": True, "found": "no", "quote": ""}]
    found = "yes" if years >= need and shown else "listed" if years >= need else "partly" if years >= need / 2 else "no"
    return [{"text": f"{need:g} years of experience", "must": True, "found": found, "quote": f"{years:g} years in the {'resume' if shown else 'form only'}"}]


POINTS = {"yes": 1.0, "listed": 0.6, "partly": 0.5, "no": 0.0}


def match_score(rows, by):
    """Must-haves count three times. A skill that is only listed counts less than one shown in work."""
    total = sum(3 if r["must"] else 1 for r in rows)
    if not total:
        return None
    n = round(100 * sum((3 if r["must"] else 1) * POINTS[r["found"]] for r in rows) / total)
    return n if by == "ai" else min(n, WORDS_ONLY_MOST)


# ---------------------------------------------------------------- the projects


def quality(link, app):
    """0 to 100 for one link that opens, with the reasons for points not given."""
    f, why, k = link.get("facts") or {}, [], link["kind"]
    if k == "repo":
        n = 60 + 15 * (f.get("commits", 0) >= 10) + 10 * (f.get("readme", 0) >= 300) + 15
        if f.get("commits", 0) <= 2:
            n = min(n, 40)
            why.append(f"only {f.get('commits', 0)} commits")
        if f.get("created", "") >= (app.applied_on - 14 * DAY).isoformat():
            n = min(n, 50)
            why.append("made in the two weeks before applying")
        if f.get("fork"):
            n = min(n, 20)
            why.append("a copy of somebody else's repository")
        if f.get("empty"):
            n = 5
            why.append("empty")
    elif k == "github_user":
        n = 70 if f.get("own", 0) >= 3 else 50 if f.get("own") else 10
        if not f.get("own"):
            why.append("no own public repository")
    else:
        n = 50  # it opens, which says nothing about who made it
    read = (link.get("read") or {}).get("fits")
    if read == "no":
        n = min(n, 10)
        why.append("it is not what the resume says")
    elif read == "partly":
        n = round(n * 0.6) if k in ("repo", "github_user") else 55
        why.append("it fits the resume only partly")
    elif read == "yes" and k not in ("repo", "github_user"):
        n = 100
    return n, why


def is_own(link):
    """Links to an employer or a certificate say nothing about the person's projects."""
    read = link.get("read") or {}
    if link["kind"] in ("web", "code") and "own" in read:
        return read["own"]
    return link["kind"] in ("repo", "github_user", "code", "store", "app") or bool(link.get("given"))


def grade(s, app):
    own, gone, points, reasons = [], [], [], []
    for x in s.links:
        x["state"], x["own"] = web.state(x), x["kind"] != "by_hand" and is_own(x)
        x.pop("points", None)
        x["why"] = []
        if not x["own"]:
            continue
        own.append(x)
        if x["state"] == "ok":
            x["points"], x["why"] = quality(x, app)
            points.append(x["points"])
        elif x["state"] == "gone":
            x["points"] = 0
            gone.append(x)
            points.append(0)
    unread = not app.candidate.resume_text  # its links are not known either
    open_ = [x for x in s.links if x["state"] in ("waiting", "failing")]
    s.proof = round(sum(points) / len(points)) if points else 0 if app.job.needs_projects and not own and not unread else None
    s.match = match_score(s.requirements, s.by)
    s.score = s.match if s.proof is None or s.match is None else round(0.7 * s.match + 0.3 * s.proof)
    serious = [d for d in s.differences if d["level"] == "serious"]
    other = any(d["field"] == "Person" for d in s.differences)
    if s.score is not None and (gone or other):
        s.score = min(s.score, 40)
    reasons += [f"{x['url']} was looked at {len(x['checks'])} times. {x['checks'][-1]['note']}" for x in gone]
    if app.job.needs_projects and not own and not unread:
        reasons.append("This job asks for proof of projects, and the application has no project link.")
    if gone or app.job.needs_projects and s.proof == 0 and not [x for x in own if x in open_]:
        s.advice = "turn_down"
    elif unread or s.score is None or serious:
        s.advice = "look"
        reasons.append("There is no resume, or its text could not be read." if unread else "The resume may belong to somebody else." if other else " ".join(d["note"] for d in serious) if serious else "The job lists no skills or requirements to compare with.")
    else:
        s.advice = "strong" if s.score >= 75 else "possible" if s.score >= 50 else "weak"
        lacking = [r["text"] for r in s.requirements if r["must"] and r["found"] == "no"]
        if lacking:
            reasons.append(f"Not shown in the resume: {', '.join(lacking[:6])}.")
    reasons += [f"{x['url']}: {', '.join(x['why'])}." for x in own if x["why"]]
    reasons += [f"{x['url']} did not open. It is tried again before it counts." for x in open_ if x["state"] == "failing"]
    s.reasons = reasons
    s.status = "checking" if open_ else "done"
    s.next_check = min((d for x in s.links if (d := web.due(x))), default=None)


# ---------------------------------------------------------------- running it


def run(app, user=None, again=True, online=None):
    """`again` reads everything anew; the timer only looks at links that are due."""
    from ai import features, service
    from core.db import in_practice

    online = not in_practice() if online is None else online
    s = Screening.objects.filter(application=app).first() or Screening(application=app)
    old = {x["url"]: x for x in s.links}
    given = web.unique(app.answers.get("links") or [])
    s.links = [old.get(u) or {"url": u, "kind": web.kind(u), "given": u in given, "checks": []} for u in web.unique([*given, *app.candidate.resume_links])]
    now = timezone.now()
    if online:
        for x in s.links:
            d = web.due(x)
            if x["kind"] != "by_hand" and not x.get("fixed") and (again or d and d <= now):
                web.check(x, now)
    if again or not s.pk:
        s.requirements, s.by, s.note = requirements(app, user) if app.candidate.resume_text else ([], "words", "")
        s.differences = differences(app)
    new = [x for x in s.links if web.state(x) == "ok" and x.get("text") and "read" not in x]
    if new and service.ready(user, "resume") and app.candidate.resume_text:
        try:
            for x, r in zip(new, features.read_links(user, app, new)):
                x["read"] = r
        except service.AiProblem as e:
            s.note = f"AI could not read the links: {e.message}"[:300]
    grade(s, app)
    s.checked_at = now
    s.save()
    if again and online:
        from . import rounds

        rounds.after_screening(app, s)
    return s


def show(s):
    if not s:
        return None
    keys = ("url", "kind", "state", "own", "points", "why", "facts", "checks")
    return {**{k: getattr(s, k) for k in ("status", "score", "match", "proof", "advice", "reasons", "requirements", "differences", "by", "note", "checked_at", "next_check")}, "advice_label": s.get_advice_display(),
            "links": [{**{k: x.get(k) for k in keys}, "says": (x.get("read") or {}).get("why", "")} for x in s.links]}


def queue(app):
    from core.db import in_practice, on_commit
    from core.tasks import screen

    if not in_practice():
        on_commit(lambda: screen.delay(app.pk))


def run_due():
    rows = Application.objects.filter(screening__next_check__lte=timezone.now()).exclude(stage__in=OVER).select_related("candidate", "job").order_by("screening__next_check")[:40]
    for app in rows:
        run(app, again=False)
    return len(rows)
