"""The demo as a story: who to be, which screen to open, what to say. Used by the guided demo and by docs/DEMO.md."""

# Account: role that is opened, what the card on the first screen says.
PEOPLE = {
    "hr_head": ("hr_head", "Sees the whole group and what is late"),
    "employee": ("employee", "Punches in, asks for leave, reads a payslip"),
    "manager": ("manager", "Sees who is in and answers requests"),
    "site_supervisor": ("site_supervisor", "Runs attendance and the roster at a site"),
    "recruiter": ("recruiter", "Moves candidates from applied to joined"),
    "hr_exec": ("hr_exec", "Keeps records, onboarding and letters"),
    "payroll": ("payroll", "Prepares the monthly pay"),
    "payroll2": ("payroll", "Checks and approves the pay"),
    "management": ("management", "Sees totals and trends, not records"),
    "sysadmin": ("sysadmin", "Decides who can do what"),
}

# who, title, what to say, what to do, address, control to point at
STEPS = [
    ("employee", "The day starts with one tap", "Every worker has the same first screen: am I in, how much leave do I have, when am I paid. It works on any phone, and a punch made without a network is sent later.",
     "Press “Punch in”.", "/", "punch"),
    ("employee", "Leave without a form", "The balance is shown before asking. Holidays and weekly offs are not counted, and the request goes to the right person by itself.",
     "Press “Apply for leave”, choose a day next week, and send it.", "/leave", "new"),
    ("manager", "The manager sees the same day", "This is the paper attendance register everybody knows, but live. Whoever is not in yet is easy to spot.",
     "Point at the last column. The person who punched a minute ago is in it.", "/", "who"),
    ("manager", "A decision with the facts beside it", "Leave, claims, overtime and corrections wait in one list. Each request shows its balance and history, so nobody has to call HR.",
     "Open the leave request you just sent and approve it.", "/approvals", ""),
    ("site_supervisor", "Attendance at the gate", "Sites without computers use one shared phone or a camera at the gate, and attendance is taken by face. A photo held up to the camera is meant to be refused, and only workers who agreed are recognised.",
     "Point at “Shared phone”. To show it live, open that page on a phone and register your own face.", "/", "phone"),
    ("recruiter", "Hiring on one board", "Each column is a stage. The number on a card is the resume check: how well the resume fits the job, and whether the links in it are real. It advises. A person decides, and gives the reason.",
     "Drag a card to the next column.", "/pipeline", "board"),
    ("hr_exec", "One record for each person", "Job, documents, pay, assets, training and every change with its date are in one place. Nothing is typed twice.",
     "Open “Changes” to show who changed what, and when.", "/people/{person}", ""),
    ("payroll", "Pay, step by step", "The run collects attendance, leave and loans by itself, compares with last month and lists what looks wrong. Whoever prepares a run cannot approve it.",
     "Open “Changes since last run”.", "/payroll/{run}", "steps"),
    ("employee", "A payslip that explains itself", "Most questions to HR are about pay. Here each amount says how it was worked out.",
     "Press “Basic pay”.", "/payslip/{slip}", "lines"),
    ("hr_head", "The whole group on one page", "People at work today, positions to fill, and work that is late, across three companies. Each number opens the records behind it.",
     "Press any number under “Work waiting”.", "/", "work"),
    ("management", "Totals for the board, not people", "Management sees headcount, cost, attrition and attendance as totals. This role cannot open anybody else's record, pay or leave: the server refuses, not only the screen.",
     "Press “Show table” on a chart to see the numbers behind it.", "/", ""),
    ("sysadmin", "Who can do what", "One table decides what each role sees, in screens, exports, search and the assistant. The administrator runs the system and still cannot see anybody's pay.",
     "Choose “Manager” to see what managers can do.", "/permissions", "roles"),
]


def addresses():
    """The records the story opens, looked up in today's data."""
    from core.models import User
    from payroll.models import PayrollRun, Payslip

    e = User.objects.filter(username="demo.employee").values_list("employee", flat=True).first()
    slips = Payslip.objects.filter(employee=e, run__published_at__isnull=False).order_by("-end")
    runs = PayrollRun.objects.order_by("-end")
    slip, run = slips.filter(lop_days__gt=0).first() or slips.first(), runs.filter(status="verified").first() or runs.exclude(status="draft").first()
    return {"person": e, "slip": slip and slip.pk, "run": run and run.pk}


def told(user):
    from core.models import Role, User

    names = dict(User.objects.filter(username__in=[f"demo.{k}" for k in PEOPLE], is_active=True).values_list("username", "full_name"))
    roles = dict(Role.objects.values_list("key", "name"))
    people = [{"who": k, "name": names[f"demo.{k}"], "role": role, "title": roles[role] + (", second person" if k == "payroll2" else ""), "about": about} for k, (role, about) in PEOPLE.items() if f"demo.{k}" in names]
    found = addresses()
    steps = [{"who": w, "title": t, "say": say, "do": do, "url": url.format(**found), "control": control} for w, t, say, do, url, control in STEPS if f"demo.{w}" in names and all(found[k] for k in found if f"{{{k}}}" in url)]
    me = user.username.removeprefix("demo.") if user.is_authenticated else ""
    return {"people": people, "steps": steps, "me": me if me in PEOPLE else ""}
