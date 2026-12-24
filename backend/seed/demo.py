"""An invented company group with a year of data. Used for the demo, the practice database and speed tests."""
import datetime
import multiprocessing
import random
from decimal import Decimal

from django.db import connections
from django.utils import timezone

from core.dates import DAY, add_months, at, days, tax_year
from core.db import atomic, current_db, use_db

from . import demo_text as T
from . import exams

D, IST = datetime.date, "Asia/Kolkata"
ROLES = {"employee": "Employee", "team_lead": "Team lead", "manager": "Manager", "dept_head": "Department head", "recruiter": "Recruiter", "hr_exec": "HR executive", "hr_admin": "HR admin", "payroll": "Payroll", "payroll2": "Payroll checker", "hr_head": "HR head", "management": "Management", "chief": "CEO", "site_supervisor": "Site supervisor", "sysadmin": "System admin", "candidate": "Candidate"}
FIXED = [(1, 26, "Republic Day"), (5, 1, "May Day"), (8, 15, "Independence Day"), (10, 2, "Gandhi Jayanti"), (12, 25, "Christmas")]
LOCAL = {"TN": [(1, 15, "Pongal"), (4, 14, "Tamil New Year")], "KA": [(11, 1, "Kannada Rajyotsava")], "MH": [(5, 1, "Maharashtra Day"), (2, 19, "Shivaji Jayanti")], "TS": [(6, 2, "Telangana Formation Day")]}


def month_start(d):
    return d.replace(day=1)


def crew_shift(pk, month):
    return ("A", "B", "N")[(pk + month.year * 12 + month.month) % 3]


HOURS = {"G": (9, 18), "A": (6, 14), "B": (14, 22), "N": (22, 6)}


def attendance_part(alias, ids, start, end):
    """Punches, leave and attendance for some of the people. Runs in its own process."""
    from people.models import Employee
    from workforce import engine
    from workforce.models import LeaveLedger, LeaveRequest, LeaveType, Punch

    with use_db(alias):
        types = {t.code: t for t in LeaveType.objects.all()}
        hols = {st: {D(y, m, d) for y in range(start.year, end.year + 1) for m, d, _ in FIXED + LOCAL.get(st, [])} for st in LOCAL}
        for i in range(0, len(ids), 200):
            punches, leaves = [], []
            for e in Employee.objects.filter(pk__in=ids[i:i + 200]).select_related("site__state", "category", "department", "pay_cycle"):
                rnd = random.Random(e.pk)
                five, crew = e.pay_cycle.code == "CORP", e.department.code == "PROD"
                staff = e.category.pay_basis == "monthly" and not e.contractor_id
                off = hols.get(e.site.state.code, set())
                left = {"CL": 9, "SL": 6}
                skip = set()
                for d in days(max(start, e.joined_on), min(end, e.left_on or end)):
                    if d.weekday() == 6 or (five and d.weekday() == 5) or d in off or d in skip:
                        continue
                    x = rnd.random()
                    if staff and x < 0.035:
                        code = "SL" if rnd.random() < 0.35 else "CL"
                        n = Decimal("0.5") if code == "CL" and rnd.random() < 0.2 else Decimal(1)
                        if left[code] >= n and (d - e.joined_on).days > 60:
                            left[code] -= n
                            leaves.append(LeaveRequest(employee=e, leave_type=types[code], start=d, end=d, half="start" if n < 1 else "", days=n, reason=rnd.choice(["Family function", "Not well", "Personal work", "Child's school"]), status="approved", counted_dates={d.isoformat(): float(n)}))
                            if n == 1:
                                continue
                            punches += [Punch(employee=e, at=at(d, datetime.time(13, rnd.randrange(30)), IST), direction="in", source="web", site=e.site), Punch(employee=e, at=at(d, datetime.time(18, rnd.randrange(30)), IST), direction="out", source="web", site=e.site)]
                            continue
                    elif x < (0.045 if staff else 0.06):
                        continue
                    a, b = HOURS[crew_shift(e.pk, month_start(d)) if crew else "G"]
                    late = rnd.randrange(12, 50) if rnd.random() < 0.04 else -rnd.randrange(0, 15)
                    t_in = at(d, datetime.time(a), IST) + datetime.timedelta(minutes=late, seconds=rnd.randrange(60))
                    extra = rnd.randrange(70, 150) if crew and rnd.random() < 0.05 else rnd.randrange(0, 20)
                    t_out = at(d + DAY if b < a else d, datetime.time(b), IST) + datetime.timedelta(minutes=extra, seconds=rnd.randrange(60))
                    src = "web" if five else "kiosk"
                    miss = rnd.random()
                    if miss > 0.004 and t_in <= timezone.now():
                        punches.append(Punch(employee=e, at=t_in, direction="in", source=src, site=e.site))
                    if miss < 0.988 and t_out <= timezone.now():
                        punches.append(Punch(employee=e, at=t_out, direction="out", source=src, site=e.site))
            Punch.objects.bulk_create(punches, batch_size=4000)
            LeaveRequest.objects.bulk_create(leaves, batch_size=1000)
            LeaveLedger.objects.bulk_create([LeaveLedger(employee_id=q.employee_id, leave_type_id=q.leave_type_id, date=q.start, kind="taken", days=-q.days, request=q, reference=f"leave:{q.pk}") for q in leaves], batch_size=1000)
            engine.calculate(ids[i:i + 200], start, end)


class Demo:
    def __init__(self, size, password, prefix="demo.", say=print, jobs=3):
        self.size, self.password, self.prefix, self.say, self.jobs = size, password, prefix, say, jobs
        self.rnd = random.Random(26)
        self.today = timezone.localdate()
        self.first = add_months(month_start(self.today), -12)  # twelve closed months before this one
        self.users = {}

    def run(self):
        for step in ("masters", "people", "accounts", "pay_setup", "history", "attendance", "payroll", "work", "hiring", "growth", "engage", "relations", "exits", "monitor"):
            began = timezone.now()
            getattr(self, step)()
            self.say(f"{step}: {(timezone.now() - began).total_seconds():.0f}s")

    # ------------------------------------------------------------ setup

    def masters(self):
        from contractors.models import Contractor, WorkOrder
        from org.models import Band, BusinessUnit, Company, CostCentre, Department, Designation, EmployeeCategory, Grade, Group, Holiday, HolidayCalendar, Project, Region, Site, State
        from payroll.models import PayCycle
        from workforce.models import AttendancePolicy, LeavePolicy, LeaveType, Shift, ShiftAssignment

        st = {s.code: s for s in State.objects.filter(code__in=["TN", "KA", "MH", "TS"])}
        g = Group.objects.create(code="VELDRA", name="Veldra Group")
        self.co = {c: Company.objects.create(code=c, name=n, legal_name=f"{n} Private Limited", group=g, state=st[s], employee_code_prefix=c, address=a, signatory_name="Meera Sundaram", signatory_title="Head of Human Resources") for c, n, s, a in [
            ("VIN", "Veldra Infrastructure", "TN", "14 Example Road, Chennai"), ("VPL", "Veldra Polymers", "TN", "Plot 9, Sample Industrial Estate, Hosur"), ("VFS", "Veldra Facility Services", "TS", "2 Demo Street, Hyderabad")]}
        for c in self.co.values():
            BusinessUnit.objects.create(code=f"{c.code}-BU", name=f"{c.name} operations", company=c)
        south, west = Region.objects.create(code="SOUTH", name="South"), Region.objects.create(code="WEST", name="West")
        south.states.set([st["TN"], st["KA"], st["TS"]])
        west.states.set([st["MH"]])
        rows = [("HO", "Chennai head office", "VIN", "head_office", "TN", "Chennai", "13.0500", "80.2400"), ("CBE", "Coimbatore flyover", "VIN", "project_site", "TN", "Coimbatore", "11.0168", "76.9558"), ("BLR", "Bengaluru ring road", "VIN", "project_site", "KA", "Bengaluru", "12.9716", "77.5946"), ("PNQ", "Pune depot", "VIN", "project_site", "MH", "Pune", "18.5204", "73.8567"),
                ("HSR", "Hosur plant", "VPL", "plant", "TN", "Hosur", "12.7409", "77.8253"), ("NSK", "Nashik plant", "VPL", "plant", "MH", "Nashik", "19.9975", "73.7898"), ("MAS", "Chennai service centre", "VFS", "branch", "TN", "Chennai", "13.0827", "80.2707"), ("HYD", "Hyderabad service centre", "VFS", "branch", "TS", "Hyderabad", "17.3850", "78.4867")]
        self.site = {c: Site.objects.create(code=c, name=n, company=self.co[co], kind=k, state=st[s], region=west if s == "MH" else south, local_body="Chennai" if city == "Chennai" else "", city=city, latitude=la, longitude=lo, geofence_m=300) for c, n, co, k, s, city, la, lo in rows}
        self.dept = {c: Department.objects.create(code=c, name=n) for c, n in [("MGMT", "Management"), ("HR", "Human resources"), ("FIN", "Finance"), ("IT", "Information technology"), ("PROJ", "Projects"), ("PROD", "Production"), ("QUAL", "Quality"), ("EHS", "Safety"), ("STORE", "Stores"), ("FAC", "Facility services"), ("SALES", "Sales")]}
        bands = [Band.objects.create(code=f"B{i}", name=n, level=i) for i, n in enumerate(["Workmen", "Staff", "Managers", "Leaders"], 1)]
        self.grade = {c: Grade.objects.create(code=c, name=n, band=bands[b], level=i, notice_days=nd, probation_months=pm) for i, (c, n, b, nd, pm) in enumerate([("W1", "Worker", 0, 15, 3), ("W2", "Skilled worker", 0, 30, 3), ("S1", "Staff", 1, 30, 6), ("S2", "Senior staff", 1, 60, 6), ("M1", "Manager", 2, 60, 6), ("M2", "Senior manager", 2, 90, 6), ("L1", "Leader", 3, 90, 0)], 1)}
        self.desig = {c: Designation.objects.create(code=c, name=n, grade=self.grade[gr]) for c, n, gr in [("CEO", "Group chief executive", "L1"), ("HEAD", "Department head", "M2"), ("MGR", "Manager", "M1"), ("SUP", "Site supervisor", "S2"), ("SE", "Site engineer", "S2"), ("EXE", "Executive", "S1"), ("QI", "Quality inspector", "S1"), ("SO", "Safety officer", "S2"), ("OPR", "Machine operator", "W2"), ("TECH", "Technician", "W2"), ("HLP", "Helper", "W1"), ("GET", "Graduate trainee", "S1"), ("APR", "Apprentice", "W1")]}
        self.cat = {c: EmployeeCategory.objects.create(code=c, name=n, pay_basis=p, employment_type=t, probation_months=m) for c, n, p, t, m in [("STAFF", "Monthly staff", "monthly", "permanent", None), ("DAILY", "Daily-wage labour", "daily", "temporary", 3), ("CONTRACT", "Contract worker", "daily", "contract", 0), ("TRAINEE", "Trainee", "monthly", "trainee", 12), ("APPR", "Apprentice", "monthly", "apprentice", 0)]}
        self.cc = {s.code: CostCentre.objects.create(code=f"CC-{s.code}", name=s.name, company=s.company, ledger_code=f"5{i:03d}") for i, s in enumerate(self.site.values(), 1)}
        self.project = {c: Project.objects.create(code=f"P-{c}", name=self.site[c].name, company=self.co["VIN"], site=self.site[c], start=add_months(self.first, -8)) for c in ("CBE", "BLR", "PNQ")}
        self.cycle = {"CORP": PayCycle.objects.create(code="CORP", name="Corporate, 26th to 25th", start_day=26, pay_day=28), "SITE": PayCycle.objects.create(code="SITE", name="Sites, 1st to last day", start_day=1, pay_day=5)}
        for s in st.values():
            cal = HolidayCalendar.objects.create(code=f"HOL-{s.code}", name=f"{s.name} holidays", state=s)
            seen = {}
            for y in range(self.first.year, self.today.year + 2):
                for m, d, n in FIXED + LOCAL.get(s.code, []):
                    seen.setdefault(D(y, m, d), n)
            Holiday.objects.bulk_create([Holiday(calendar=cal, date=d, name=n) for d, n in seen.items()])
        self.shift = {c: Shift.objects.create(code=c, name=n, start=datetime.time(a), end=datetime.time(b), break_minutes=br, allowance=al) for c, n, a, b, br, al in [("G", "General", 9, 18, 60, 0), ("A", "Morning", 6, 14, 30, 0), ("B", "Evening", 14, 22, 30, 50), ("N", "Night", 22, 6, 30, 100)]}
        ShiftAssignment.objects.create(shift=self.shift["G"], start=D(2015, 1, 1), week_offs=[6])
        for c in ("HO", "MAS", "HYD"):
            ShiftAssignment.objects.create(site=self.site[c], shift=self.shift["G"], start=D(2015, 1, 1), week_offs=[5, 6])
        AttendancePolicy.objects.create(name="Group standard", late_count_half_day=3)
        AttendancePolicy.objects.create(name="Project sites", company=self.co["VIN"], category=self.cat["DAILY"], require_location=False)
        types = {c: LeaveType.objects.create(code=c, name=n, kind=k, paid=p, colour=col) for c, n, k, p, col in [("CL", "Casual leave", "regular", True, "#2f49b0"), ("SL", "Sick leave", "regular", True, "#a8452c"), ("EL", "Earned leave", "regular", True, "#1f7a5c"), ("CO", "Comp-off", "comp_off", True, "#8a6100"), ("ML", "Maternity leave", "maternity", True, "#9c3f7d"), ("PL", "Paternity leave", "paternity", True, "#2f6f9f"), ("LWP", "Unpaid leave", "unpaid", False, "#6b6b76")]}
        for code, kw in [("CL", dict(days_per_year=12, accrual="monthly", max_consecutive=3)), ("SL", dict(days_per_year=8, accrual="yearly", document_after_days=3)), ("EL", dict(days_per_year=15, accrual="monthly", sandwich=True, notice_days=7, carry_forward_max=30, encash_max=15, allow_half_day=False)), ("CO", dict(days_per_year=0, accrual="none", comp_off_expiry_days=60)),
                         ("ML", dict(days_per_year=182, accrual="none", gender="female", min_service_days=80)), ("PL", dict(days_per_year=5, accrual="yearly", gender="male")), ("LWP", dict(days_per_year=0, accrual="none"))]:
            LeavePolicy.objects.create(leave_type=types[code], **kw)
        LeavePolicy.objects.create(leave_type=types["CL"], state=st["MH"], days_per_year=8, accrual="monthly", max_consecutive=3)
        self.leave_types = types
        self.contractor = [Contractor.objects.create(code=c, name=n, contact=p, licence_number=f"DEMO-{c}", licence_expiry=self.today + DAY * k) for c, n, p, k in [("SRL", "Sample Rigging and Labour", "Contact one", 24), ("DMS", "Demo Manpower Services", "Contact two", 210)]]
        self.order = [WorkOrder.objects.create(number=f"WO-{i:03d}", contractor=k, company=self.site[s].company, site=self.site[s], start=self.first, end=self.today + DAY * e, approved_manpower=max(4, self.size // 25), daily_rate=820, service_charge_percent=8, scope=w) for i, (k, s, e, w) in enumerate([(self.contractor[0], "CBE", 26, "Shuttering and rigging"), (self.contractor[1], "HSR", 190, "Loading and packing")], 1)]

    # ------------------------------------------------------------ people

    def person(self, n, **kw):
        from people.models import Employee

        r = self.rnd
        female = r.random() < 0.32
        first, last = r.choice(T.FEMALE if female else T.MALE), r.choice(T.LAST)
        born = D(self.today.year - r.randrange(21, 57), r.randrange(1, 13), r.randrange(1, 29))
        youngest = {"CEO": 44, "HEAD": 36, "MGR": 30}.get(kw["designation"].code, 19)  # on the day of joining
        born = min(born, kw["joined_on"] - DAY * (365 * youngest + 10 + n * 37 % 1300))
        site = kw["site"]
        e = Employee(code=f"{site.company.code}{n:05d}", first_name=first, last_name=last, gender="female" if female else "male", birth_date=born, marital_status=r.choice(["single", "married"]), blood_group=r.choice(["A+", "B+", "O+", "AB+", "O-"]), phone=f"90000{n:05d}", personal_email=f"person{n}@example.com",
                     current_address=f"{r.randrange(1, 200)} Example Street, {site.city}", company=site.company, cost_centre=self.cc[site.code], project=self.project.get(site.code), pan=f"{''.join(r.choice('ABCDEFGHJKLMNPRSTUVWXYZ') for _ in range(3))}P{last[0]}{r.randrange(1000, 9999)}{r.choice('ABCDEFGHJK')}", uan=f"1000{n:08d}", esi_number=f"99{n:08d}", **kw)
        if e.category.code != "CONTRACT" and e.category.pay_basis == "monthly":
            e.work_email = f"{first}.{last}.{n}@veldra.example".lower()
        return e

    def joined(self):
        r = self.rnd
        if r.random() < 0.2:
            return self.first + DAY * r.randrange((self.today - self.first).days - 5)
        return self.first - DAY * r.randrange(40, 3000)

    def people(self):
        from contractors.models import Deployment
        from people.models import BankAccount, Employee, JobRecord
        from people.services import job_values, probation_end

        old = self.first - DAY * 1500
        n = 0

        def make(site, dept, desig, cat="STAFF", manager=None, joined=None, **kw):
            nonlocal n
            n += 1
            des = self.desig[desig]
            corp = self.site[site].kind in ("head_office", "branch") and cat != "DAILY"
            e = self.person(n, site=self.site[site], department=self.dept[dept], designation=des, grade=des.grade, category=self.cat[cat], manager=manager, joined_on=joined or self.joined(), pay_cycle=self.cycle["CORP" if corp else "SITE"], **kw)
            e.status = "active"
            e.probation_end = probation_end(e)
            if e.probation_end and e.probation_end < self.today - DAY * 20:
                e.confirmed_on = e.probation_end + DAY
            return e

        ceo = make("HO", "MGMT", "CEO", joined=old)
        ceo.save()
        self.heads = {}
        for d, site in [("HR", "HO"), ("FIN", "HO"), ("IT", "HO"), ("PROJ", "HO"), ("PROD", "HSR"), ("QUAL", "HSR"), ("EHS", "HO"), ("STORE", "HO"), ("FAC", "MAS"), ("SALES", "HO")]:
            h = make(site, d, "HEAD", manager=ceo, joined=old + DAY * 30)
            h.save()
            self.heads[d] = h
            self.dept[d].head = h
            self.dept[d].save()
        self.dept["MGMT"].head = ceo
        self.dept["MGMT"].save()
        self.staff = {}
        for key, dept, k in [("hr_exec", "HR", 3), ("recruiter", "HR", 2), ("payroll", "FIN", 3), ("sysadmin", "IT", 1)]:
            self.staff[key] = [make("HO", dept, "EXE", manager=self.heads[dept], joined=old + DAY * (60 + i)) for i in range(k)]
            for e in self.staff[key]:
                e.save()
        self.site_mgr, self.sups = {}, {}
        for s, d in [("CBE", "PROJ"), ("BLR", "PROJ"), ("PNQ", "PROJ"), ("HSR", "PROD"), ("NSK", "PROD"), ("MAS", "FAC"), ("HYD", "FAC"), ("HO", "SALES")]:
            m = make(s, d, "MGR", manager=self.heads[d], joined=old + DAY * 90)
            m.save()
            self.site_mgr[s] = m
            self.sups[s] = [make(s, d, "SUP", manager=m, joined=old + DAY * (120 + i)) for i in range(max(1, self.size // 250))]
            for e in self.sups[s]:
                e.save()
        # A team for the demo employee and manager.
        self.team = [make("CBE", "PROJ", d, manager=self.site_mgr["CBE"], joined=old + DAY * (150 + i)) for i, d in enumerate(["SE", "SE", "QI", "SO", "EXE", "SE", "QI"])]
        for e in self.team:
            e.save()
        plan = [("CBE", "PROJ", 16), ("BLR", "PROJ", 14), ("PNQ", "PROJ", 11), ("HSR", "PROD", 22), ("NSK", "PROD", 13), ("MAS", "FAC", 9), ("HYD", "FAC", 8), ("HO", "SALES", 7)]
        rows, order = [], []
        total = self.size - n
        contract = {"CBE": self.order[0], "HSR": self.order[1]}
        for _ in range(total):
            s, d, _ = self.rnd.choices(plan, [p[2] for p in plan])[0]
            x = self.rnd.random()
            boss = self.rnd.choice(self.sups[s])
            if s == "HO" or x < 0.28:
                e = make(s, self.rnd.choice([d, d, "QUAL", "STORE", "EHS"]) if s != "HO" else self.rnd.choice(["SALES", "FIN", "IT", "HR", "PROJ"]), self.rnd.choice(["EXE", "SE", "QI", "SO"] if s != "HO" else ["EXE", "EXE", "SE"]), manager=self.site_mgr[s])
            elif x < 0.72:
                e = make(s, d, self.rnd.choice(["HLP", "OPR", "TECH"]), "DAILY" if d == "PROJ" or x < 0.45 else "STAFF", manager=boss)
            elif x < 0.86 and s in contract:
                e = make(s, d, "HLP", "CONTRACT", manager=boss, contractor=contract[s].contractor)
                e.confirmed_on = None
            elif x < 0.93:
                e = make(s, d, "GET", "TRAINEE", manager=self.site_mgr[s])
            else:
                e = make(s, d, "APR", "APPR", manager=boss)
            rows.append(e)
        for e in rows:
            e.search = f"{e.code} {e.name} {e.work_email}".lower()[:300]
        # One in twelve has left in the past year.
        for e in rows:
            if self.rnd.random() < 0.08 and e.joined_on < self.today - DAY * 120 and not e.contractor_id:
                e.left_on = max(self.first + DAY * 35, e.joined_on + DAY * 40) + DAY * self.rnd.randrange(300)
                if e.left_on >= self.today - DAY * 3:
                    e.left_on = None
                else:
                    e.status = "separated"
        Employee.objects.bulk_create(rows, batch_size=500)
        everyone = list(Employee.objects.select_related("site").order_by("pk"))
        JobRecord.objects.bulk_create([JobRecord(employee=e, start=e.joined_on, **job_values(e)) for e in everyone], batch_size=1000)
        BankAccount.objects.bulk_create([BankAccount(employee=e, bank_name="Demo Bank", account_holder=e.name, account_number=f"5000{e.pk:010d}", ifsc="DEMO0000001", effective_from=e.joined_on, verified=True) for e in everyone if not e.contractor_id], batch_size=1000)
        for e in everyone:
            if e.contractor_id:
                w = contract[e.site.code]
                order.append(Deployment(worker=e, work_order=w, site=e.site, start=max(e.joined_on, self.first), daily_wage=self.rnd.randrange(620, 760, 10), safety_inducted_on=max(e.joined_on, self.first)))
        Deployment.objects.bulk_create(order)
        for c in self.co.values():
            c.next_employee_number = n + 1
            c.save()
        self.everyone, self.ceo = everyone, ceo

    def accounts(self):
        """Every monthly employee has an account. Only the demo accounts have a password."""
        from django.contrib.auth.hashers import make_password

        from core.models import Role, SetupTask, User, UserRole

        roles = {r.key: r for r in Role.objects.all()}
        special = {"employee": self.team[0], "manager": self.site_mgr["CBE"], "recruiter": self.staff["recruiter"][0], "hr_exec": self.staff["hr_exec"][0], "payroll": self.staff["payroll"][0], "payroll2": self.staff["payroll"][1],
                   "hr_head": self.heads["HR"], "management": self.heads["PROJ"], "chief": self.ceo, "dept_head": self.heads["PROD"], "team_lead": self.sups["HSR"][-1], "hr_admin": self.staff["hr_exec"][1], "site_supervisor": self.sups["CBE"][0], "sysadmin": self.staff["sysadmin"][0]}
        names = {e.pk: k for k, e in special.items()}
        secret, none = make_password(self.password), make_password(None)
        users = []
        for e in self.everyone:
            if e.pk in names or (e.category.pay_basis == "monthly" and not e.contractor_id):
                k = names.get(e.pk)
                users.append(User(username=f"{self.prefix}{k}" if k else e.code.lower(), email=e.work_email if not k else f"{k}@veldra.example", full_name=e.name, employee=e, password=secret if k else none, is_active=e.status != "separated"))
        User.objects.bulk_create(users, batch_size=500)
        users = list(User.objects.filter(employee__isnull=False).select_related("employee"))
        for u in users:
            if u.employee_id in names:
                self.users[names[u.employee_id]] = u
        bosses = {e.manager_id for e in self.everyone if e.manager_id}
        links = [UserRole(user=u, role=roles["employee"]) for u in users] + [
            UserRole(user=u, role=roles["team_lead" if u.employee.designation_id == self.desig["SUP"].pk else "manager"]) for u in users if u.employee_id in bosses and u.employee_id not in (self.ceo.pk, self.heads["PROJ"].pk)]  # these two see totals only
        UserRole.objects.bulk_create(links, batch_size=1000)

        def give(e, role, everywhere=False, sites=(), companies=()):
            u = next(x for x in users if x.employee_id == e.pk)
            r = UserRole.objects.create(user=u, role=roles[role], all_companies=everywhere)
            r.sites.set(sites)
            r.companies.set(companies)

        for k in ("hr_exec", "recruiter", "payroll", "sysadmin"):
            for e in self.staff[k]:
                give(e, "hr_admin" if e == special["hr_admin"] else k, True)
        give(self.heads["HR"], "hr_head", True)
        give(self.ceo, "chief", True)
        give(self.heads["PROJ"], "management", companies=[self.co["VIN"]])
        for d, e in self.heads.items():
            if d not in ("HR", "PROJ"):
                give(e, "dept_head")
        for s, people in self.sups.items():
            for e in people:
                if e == special["team_lead"]:
                    continue
                give(e, "site_supervisor", sites=[self.site[s]])
        if self.prefix == "practice.":
            SetupTask.objects.bulk_create([SetupTask(user=u, key="tour", done_at=timezone.now()) for u in self.users.values()])

    # ------------------------------------------------------------ pay

    def pay_setup(self):
        from org.models import State
        from payroll.models import BenefitEnrolment, BenefitScheme, ClaimLimit, ClaimType, EmployeeSalary, LoanType, MinimumWage, SalaryComponent, SalaryStructure, StructureLine
        from payroll.structure import breakup

        comp = {c.code: c for c in SalaryComponent.objects.all()}

        def structure(name, lines, **kw):
            s = SalaryStructure.objects.create(name=name, **kw)
            for i, (code, calc, amount, of) in enumerate(lines, 1):
                StructureLine.objects.create(structure=s, component=comp[code], calc=calc, amount=amount, of_component=comp.get(of), order=i)
            return s

        self.struct = {"corp": structure("Corporate staff", [("BASIC", "percent_ctc", 45, None), ("HRA", "percent_of", 40, "BASIC"), ("CONV", "fixed", 1600, None), ("SPECIAL", "balance", 0, None)] if "CONV" in comp else [("BASIC", "percent_ctc", 45, None), ("HRA", "percent_of", 40, "BASIC"), ("SPECIAL", "balance", 0, None)]),
                       "site": structure("Site staff", [("BASIC", "percent_ctc", 50, None), ("HRA", "percent_of", 30, "BASIC"), ("SITE", "percent_of", 15, "BASIC"), ("SPECIAL", "balance", 0, None)]), "daily": structure("Daily wage", [("BASIC", "percent_ctc", 100, None)], category=self.cat["DAILY"], is_default=True), "stipend": structure("Trainee stipend", [("BASIC", "percent_ctc", 60, None), ("SPECIAL", "balance", 0, None)], category=self.cat["TRAINEE"], is_default=True)}
        SalaryStructure.objects.filter(pk=self.struct["corp"].pk).update(is_default=True)
        band = {"W1": (190, 230), "W2": (230, 330), "S1": (320, 620), "S2": (560, 980), "M1": (1300, 2100), "M2": (2600, 3900), "L1": (6200, 6300)}
        april = D(self.first.year + (self.first.month > 4), 4, 1)
        rows, r = [], self.rnd
        for e in self.everyone:
            if e.contractor_id:
                continue
            c = e.category.code
            if c == "DAILY":
                rate = r.randrange(640, 980, 10)
                rows.append(EmployeeSalary(employee=e, structure=self.struct["daily"], start=e.joined_on, annual_ctc=0, daily_rate=rate, amounts={"BASIC": f"{rate}.00"}))
                continue
            ctc = r.randrange(*band[e.grade.code], 10) * 1000 if c == "STAFF" else r.randrange(170, 240, 10) * 1000
            s = self.struct["stipend" if c != "STAFF" else "corp" if e.pay_cycle.code == "CORP" else "site"]
            raised = c == "STAFF" and e.joined_on < april - DAY * 180 and (e.left_on is None or e.left_on > april) and april <= self.today
            rows.append(EmployeeSalary(employee=e, structure=s, start=e.joined_on, end=april - DAY if raised else None, annual_ctc=ctc, amounts=breakup(s, ctc)))
            if raised:
                new = int(ctc * (1 + r.choice([4, 6, 8, 10, 12]) / 100)) // 100 * 100
                rows.append(EmployeeSalary(employee=e, structure=s, start=april, annual_ctc=new, amounts=breakup(s, new), reason="increment"))
        EmployeeSalary.objects.bulk_create(rows, batch_size=1000)
        for s in ("TN", "KA", "MH", "TS"):
            for skill, amount in (("unskilled", 540), ("semi_skilled", 580), ("skilled", 630), ("highly_skilled", 700)):
                MinimumWage.objects.create(state=State.objects.get(code=s), skill=skill, daily_amount=amount, start=self.first, source="Invented demo figure, not a legal rate. Enter the notified rate before real use.")
        self.loan_types = [LoanType.objects.create(name="Salary advance", kind="advance", max_months_pay=1, max_instalments=3), LoanType.objects.create(name="Personal loan", kind="loan", interest_percent=6, max_months_pay=4, max_instalments=24, min_service_months=12)]
        self.claim_types = [ClaimType.objects.create(name=n, needs_bill=b) for n, b in [("Local travel", False), ("Hotel", True), ("Food while travelling", True), ("Phone and internet", True)]]
        ClaimLimit.objects.create(claim_type=self.claim_types[0], per_month=3000)
        med = BenefitScheme.objects.create(name="Group medical cover", kind="medical_insurance", provider="Sample Insurance", start=self.first, renews_on=self.today + DAY * 40, cover_amount=300000, employer_cost=450, covers_dependants=True, policy_number="GMC-DEMO-2041",
                                           helpline="1800-000-0000", claim_help="Show the insurance card at the hospital desk before treatment.\nIn an emergency, tell the helpline within 24 hours.\nIf you paid yourself, send the bills under Medical claims within 30 days.")
        safe = BenefitScheme.objects.create(name="Accident cover", kind="accident_insurance", provider="Sample Insurance", start=self.first, renews_on=self.today + DAY * 210, cover_amount=1000000, employer_cost=60, policy_number="GPA-DEMO-118", helpline="1800-000-0000",
                                            claim_help="Tell your supervisor about the accident on the same day.\nHR sends the claim for you.")
        BenefitScheme.objects.create(name="Site canteen", kind="canteen", employer_cost=600)
        BenefitEnrolment.objects.bulk_create([BenefitEnrolment(employee=e, scheme=s, start=max(e.joined_on, self.first), member_number=f"{no}-{e.pk:05d}") for s, no in ((med, "M"), (safe, "A")) for e in self.everyone if e.category.code == "STAFF" and e.status == "active"], batch_size=1000)

    def history(self):
        """Opening leave, crews on rotation, and loans that were already running."""
        from payroll import process
        from payroll.models import Loan, LoanEntry
        from workforce import leave
        from workforce.models import LeaveLedger, RosterEntry, ShiftAssignment

        r = self.rnd
        crew = [e for e in self.everyone if e.department.code == "PROD"]
        rows, m = [], self.first
        while m <= self.today + DAY * 31:
            last = add_months(m, 1) - DAY
            rows += [ShiftAssignment(employee=e, shift=self.shift[crew_shift(e.pk, m)], start=m, end=last, week_offs=[6]) for e in crew]
            m = add_months(m, 1)
        ShiftAssignment.objects.bulk_create(rows, batch_size=2000)
        RosterEntry.objects.bulk_create([RosterEntry(employee=e, date=d, shift=None if d.weekday() == 6 else self.shift[crew_shift(e.pk, month_start(d))], week_off=d.weekday() == 6, published=True) for e in crew if e.status == "active" for d in days(self.today, self.today + DAY * 10)], batch_size=2000)
        t = self.leave_types
        LeaveLedger.objects.bulk_create([LeaveLedger(employee=e, leave_type=t["EL"], date=self.first, kind="opening", days=r.randrange(0, 20), reference="opening") for e in self.everyone if e.joined_on < self.first and e.category.code == "STAFF"], batch_size=1000)
        from people.models import Employee

        # The leave year starts in January, so credits follow the calendar.
        for i in range(13):
            m = add_months(self.first, i)
            leave.accrue(m + DAY * 27 if m < month_start(self.today) else self.today, Employee.objects.filter(category__code__in=["STAFF", "TRAINEE"], joined_on__lte=add_months(m, 1)).exclude(left_on__lt=m))
            if m.month == 12 and m < month_start(self.today):
                LeaveLedger.objects.bulk_create([LeaveLedger(employee_id=e, leave_type=t["CL"], date=D(m.year, 12, 31), kind="lapsed", days=-1, reference=f"close:CL:{m.year}-12-31") for e in LeaveLedger.objects.filter(leave_type=t["CL"], date__lte=D(m.year, 12, 31)).values_list("employee", flat=True).distinct()], batch_size=1000)
        for e in r.sample([e for e in self.everyone if e.category.code == "STAFF" and e.status == "active" and e.joined_on < self.first - DAY * 400], max(4, self.size // 60)):
            amount, months = Decimal(r.randrange(20, 80, 5) * 1000), r.choice([10, 12, 18])
            start = add_months(self.first, r.randrange(1, 7))
            ln = Loan.objects.create(employee=e, type=self.loan_types[1], amount=amount, instalments=months, start_recovery=start, purpose=r.choice(["House repair", "Education fees", "Medical"]), disbursed_on=start - DAY * 10, disbursement_reference="DEMO", status="approved")
            ln.emi, ln.schedule = process.schedule(amount, months, ln.type.interest_percent, start)
            ln.save()
            LoanEntry.objects.create(loan=ln, date=ln.disbursed_on, kind="disbursed", amount=amount)

    def attendance(self):
        alias = current_db()
        ids = [e.pk for e in self.everyone]
        start = self.first - DAY * 6  # the first corporate period starts on the 26th
        jobs = min(self.jobs, max(1, len(ids) // 100))
        if jobs == 1:
            return attendance_part(alias, ids, start, self.today)
        connections.close_all()  # each process opens its own connection
        ctx = multiprocessing.get_context("fork")
        parts = [ctx.Process(target=attendance_part, args=(alias, ids[i::jobs], start, self.today)) for i in range(jobs)]
        for p in parts:
            p.start()
        for p in parts:
            p.join()
        if any(p.exitcode for p in parts):
            raise RuntimeError("Attendance could not be created.")

    def payroll(self):
        from payroll import engine, process
        from payroll.models import ComplianceItem, PayrollRun, SalaryPayment

        maker, checker = self.users["payroll"], self.users["hr_head"]
        self.slowest = 0
        for i in range(13):
            m = add_months(self.first, i)
            for code, start, end in [("CORP", add_months(m, -1).replace(day=26), m.replace(day=25)), ("SITE", m, add_months(m, 1) - DAY)]:
                for c in self.co.values():
                    if not any(e.company_id == c.pk and e.pay_cycle.code == code and not e.contractor_id for e in self.everyone):
                        continue
                    pay = end + DAY * (3 if code == "CORP" else 5)
                    run = PayrollRun.objects.create(pay_cycle=self.cycle[code], company=c, start=start, end=end, pay_date=pay, prepared_by=maker)
                    if end >= self.today:
                        continue
                    run = engine.calculate(run, maker)
                    self.slowest = max(self.slowest, float(run.seconds))
                    if m == add_months(month_start(self.today), -1) and code == "SITE" and c.code == "VPL":
                        run.exceptions.filter(severity="blocker").update(accepted_by=maker, accepted_note="Checked for the demo")
                        with atomic():
                            process.verify(run, maker)
                        continue
                    run.exceptions.filter(severity="blocker").update(accepted_by=maker, accepted_note="Checked for the demo")
                    with atomic():
                        process.verify(run, maker)
                        process.approve(run, checker)
                    run.refresh_from_db()
                    SalaryPayment.objects.filter(payslip__run=run, status="pending").update(status="paid", paid_on=pay, reference=f"DEMO{run.pk}")
                    process.finish_payment(run)
        for x in ComplianceItem.objects.filter(due__lt=self.today - DAY * 2):
            x.status, x.paid_amount, x.paid_on, x.filed_on, x.challan_number, x.owner = "filed", x.liability, x.due - DAY, x.due - DAY, f"DEMO-{x.pk}", maker
            x.save()

    # ------------------------------------------------------------ everyday work

    def ask(self, key, obj, employee):
        """Sends a request for approval the way the person would."""
        from core import workflow
        from core.models import User

        u = User.objects.filter(employee=employee).first()
        if u:
            workflow.submit(key, type(obj).objects.get(pk=obj.pk), u)

    def work(self):
        from org.models import HeadcountPlan
        from payroll.models import BenefitEnrolment, Claim, EmployeeSalary, Loan, MedicalClaim, TaxDeclaration, TravelRequest
        from people.models import Asset, AssetAllocation, Contract, EmergencyContact, EmployeeDocument, FamilyMember, Movement, ProbationReview
        from workforce.models import AttendanceDay, LeaveRequest, OutdoorRequest, OvertimeRequest, Regularisation

        r, t = self.rnd, self.today
        me = self.users["employee"].employee
        team = self.team
        others = [e for e in self.everyone if e.category.code == "STAFF" and e.status == "active" and e.joined_on < t - DAY * 90 and e.manager_id]
        for i, e in enumerate(team[1:6]):
            d = t + DAY * (5 + i)
            d += DAY * (d.weekday() == 6)
            q = LeaveRequest(employee=e, leave_type=self.leave_types["CL"], start=d, end=d, days=1, reason="Family function", counted_dates={d.isoformat(): 1.0})
            q.save()
            self.ask("leave", q, e)
        for e in r.sample(others, min(len(others), 12)):
            day = AttendanceDay.objects.filter(employee=e, exception__in=["missing_in", "missing_out"], frozen=False).first()
            if day:
                q = Regularisation.objects.create(employee=e, date=day.date, in_at=day.first_in or at(day.date, datetime.time(9), IST), out_at=day.last_out or at(day.date, datetime.time(18), IST), reason="Forgot to punch")
                self.ask("regularisation", q, e)
        d = t + DAY * (2 if (t + DAY * 2).weekday() != 6 else 3)
        for e in team[2:4]:
            self.ask("outdoor", OutdoorRequest.objects.create(employee=e, kind="on_duty", start=d, end=d, place="Client office", purpose="Progress meeting"), e)
        crew = [e for e in self.everyone if e.department.code == "PROD" and e.status == "active" and e.category.code == "STAFF" and e.designation.code not in ("HEAD", "MGR", "SUP")]
        for e in crew[:6]:
            self.ask("overtime", OvertimeRequest.objects.create(employee=e, date=t - DAY * 2, hours=2, reason="Urgent order"), e)
        for i, e in enumerate([me, *team[1:6], *r.sample(others, min(len(others), 20))]):
            q = Claim.objects.create(employee=e, type=self.claim_types[0], expense_date=t - DAY * r.randrange(3, 25), amount=r.randrange(180, 1400, 10), vendor="City cabs", description="Site visit")
            if i % 3:
                self.ask("claim", q, e)
            else:
                q.status, q.approved_amount = "approved", q.amount
                q.save()
        self.ask("travel", TravelRequest.objects.create(employee=me, purpose="Joint inspection", destination="Bengaluru", start=t + DAY * 9, end=t + DAY * 10, estimated_cost=6500, advance_requested=3000), me)
        self.ask("loan", Loan.objects.create(employee=team[-1], type=self.loan_types[0], amount=15000, instalments=3, start_recovery=add_months(month_start(t), 1), purpose="School fees"), team[-1])
        self.ask("tax-declaration", TaxDeclaration.objects.create(employee=me, year=tax_year(t), regime="new"), me)
        cost: dict[tuple, Decimal] = {}
        for x in EmployeeSalary.objects.filter(end__isnull=True, employee__status="active").select_related("employee"):
            k = (x.employee.site_id, x.employee.department_id, x.employee.designation_id)
            cost[k] = cost.get(k, Decimal(0)) + (x.annual_ctc or x.daily_rate * 312)
        for site in self.site.values():
            for dept, des, n in {(e.department_id, e.designation_id): 0 for e in self.everyone if e.site_id == site.pk and e.status == "active"} and self.strength(site):
                HeadcountPlan.objects.create(year=tax_year(t), company=site.company, site=site, department_id=dept, designation_id=des, approved=n + (n // 12) + (n > 3), salary_budget=round(cost.get((site.pk, dept, des), Decimal(0)) * Decimal("1.03"), -3), status="approved")
        kinds = {x.code: x for x in __import__("org.models", fromlist=["DocumentType"]).DocumentType.objects.all()}
        docs = []
        for e in self.everyone:
            if e.status == "active":
                docs += [EmployeeDocument(employee=e, type=kinds["AADHAAR"], number_last4=f"{r.randrange(10000):04d}", status="verified"), EmployeeDocument(employee=e, type=kinds["MEDICAL"], expires_on=t + DAY * r.randrange(-20, 700), status="verified")]
        EmployeeDocument.objects.bulk_create(docs, batch_size=1000)
        EmergencyContact.objects.bulk_create([EmergencyContact(employee=e, name=f"Contact of {e.first_name}", relation="Spouse" if e.marital_status == "married" else "Parent", phone=f"91000{e.pk:05d}") for e in self.everyone], batch_size=1000)
        spouse = FamilyMember.objects.create(employee=me, name="Kavin", relation="spouse", dependent=True)
        FamilyMember.objects.create(employee=me, name="Nila", relation="child", dependent=True)
        medical = BenefitEnrolment.objects.filter(employee=me, scheme__kind="medical_insurance").first()
        if medical:
            medical.dependants.add(spouse)  # the child is not on the policy yet, so the first screen says so
            MedicalClaim.objects.create(enrolment=medical, employee=me, patient=spouse.name, hospital="Example Hospital", treated_on=t - DAY * 12, amount=8400, status="with_insurer")
        laptops = [e for e in self.everyone if e.pay_cycle.code == "CORP" and e.status == "active"]
        assets = Asset.objects.bulk_create([Asset(tag=f"LT-{i:04d}", name="Laptop", kind="laptop", value=52000, company=e.company, site=e.site, status="allocated") for i, e in enumerate(laptops, 1)])
        AssetAllocation.objects.bulk_create([AssetAllocation(employee=e, asset=a, issued_on=max(e.joined_on, self.first), acknowledged_at=timezone.now()) for e, a in zip(laptops, assets)])
        for i in range(1, 6):
            Asset.objects.create(tag=f"LT-S{i:03d}", name="Spare laptop", kind="laptop", value=52000, company=self.co["VIN"], site=self.site["HO"])
        for e in [e for e in self.everyone if e.status == "active" and e.probation_end and not e.confirmed_on and e.probation_end <= t + DAY * 30 and not e.contractor_id][:40]:
            ProbationReview.objects.create(employee=e, due=e.probation_end)
        for e in [e for e in self.everyone if e.category.code == "APPR" and e.status == "active"]:
            Contract.objects.create(employee=e, kind="apprenticeship", number=f"APR-{e.pk}", start=e.joined_on, end=max(e.joined_on + DAY * 365, t + DAY * r.randrange(5, 300)), status="approved", trade=r.choice(["Fitter", "Electrician", "Welder"]))
        for e in r.sample(others, min(len(others), 4)):
            m = Movement.objects.create(employee=e, kind="promotion", effective_from=add_months(month_start(t), 1), new_designation=self.desig["MGR"], new_grade=self.grade["M1"], reason="Has led the team for a year")
            self.ask("movement", m, e.manager)

    def strength(self, site):
        from collections import Counter

        return [(a, b, n) for (a, b), n in Counter((e.department_id, e.designation_id) for e in self.everyone if e.site_id == site.pk and e.status == "active").items()]

    def developers(self, me):
        """A software job, whose applicants show what the check of links and forms finds. People, accounts and answers are invented."""
        from talent.models import Application, Candidate, Job, Requisition, Screening

        t, site = self.today, self.site["HO"]
        req = Requisition.objects.create(title="Web developer", company=site.company, site=site, department=self.dept["IT"], designation=self.desig["EXE"], openings=1, needed_by=t + DAY * 40, budget_ctc=900000, justification="Site reports on the phone", requested_by=self.heads["HR"], status="approved", approved_on=t - DAY * 30)
        job = Job.objects.create(requisition=req, title=req.title, slug="web-developer", company=site.company, site=site, department=req.department, openings=1, skills=["Python", "Django", "React", "PostgreSQL"], min_experience=3, status="open", posted_on=t - DAY * 20, closes_on=t + DAY * 30, recruiter=me, needs_projects=True,
                                 body="You will build the tools our sites use every day.\n\n## What you need\n- 3 years of experience\n- Python, Django, React and PostgreSQL\n- Links to projects of your own")
        self.exam["Web developer"] = job.exam = exams.add("Web developer", me)
        job.save()
        repo = dict(fork=False, empty=False, language="Python", stars=3, created=str(t - DAY * 500), pushed=str(t - DAY * 9), commits=184, readme=2400)
        look = [timezone.now() - DAY * n for n in (4, 3.95, 3)]
        yes = [{"at": x.isoformat(), "result": "ok", "note": "Public repository."} for x in look[::2]]
        no = [{"at": x.isoformat(), "result": "gone", "note": "The GitHub account exists, but this repository is private or does not exist."} for x in look]
        work = "Built the stock app with Python and Django.\nWrote its screens in React.\nMoved 2 million rows to PostgreSQL."
        for i, (name, years, dates, text, link, checks, facts, channel, says) in enumerate([
                ("Ishaan Pillai", 4, "Jan 2022 - Present", work, "stock-app", yes, repo, "Careers site", None),
                ("Ritika Bansal", 5, "Mar 2021 - Present", work, "site-planner", no, {}, "Careers site", None),
                ("Farhan Qureshi", 4, "Feb 2022 - Present", work, "shop-template", yes, {**repo, "fork": True, "commits": 2}, "Referral", None),
                ("Lavanya Iyer", 6, "Jun 2024 - Present", "Wrote reports in Python.\nSkills: Python, Django, React, PostgreSQL", "report-tool", yes, {**repo, "commits": 31}, "Careers site", None),
                ("Naveen Rao", 3, "Jan 2023 - Present", "Built pages with React and Django.", "", [], {}, "Careers site", None),
                ("Gaurav Sethi", 4, "Jan 2022 - Present", work, "stock-tool", yes, repo, "Careers site", "Someone Else")]):
            n, url = 9000 + i, f"https://github.com/invented-{name.split()[0].lower()}/{link}"
            mail = f"candidate{n}@example.com"
            c = Candidate.objects.create(name=name, email=mail, phone=f"92000{n:05d}", location="Chennai", experience_years=years, notice_days=30, skills=job.skills, source="referral" if channel == "Referral" else "careers_site", consent_at=timezone.now(), resume_links=[url] if link else [],
                                         resume_text=f"{says or name}\n{'other@example.com' if says else mail}\n{'' if says else f'92000{n:05d}'}\nDeveloper, Example Works, {dates}\n{work if says else text}\n{url if link else ''}")
            app = Application.objects.create(job=job, candidate=c, reference=f"W{i:05d}", stage="applied", applied_on=t - DAY * 5, stage_since=timezone.now() - DAY * (i % 4), channel=channel, answers={"name": name, "email": mail, "experience_years": str(years)})
            Screening.objects.create(application=app, links=[{"url": url, "kind": "repo", "given": False, "fixed": True, "checks": checks, "facts": facts}] if link else [])
            if i == 0:  # passed the exam, and waits for the first technical interview
                exams.sat(app, job.exam, 7, 1)
                Application.objects.filter(pk=app.pk).update(stage="interview")
            elif i == 3:  # a good mark, with signs for a person to look at
                exams.sat(app, job.exam, 8, 1, [("left_page", 11, 4), ("several", 8, 2)])
                Application.objects.filter(pk=app.pk).update(stage="assessment")

    def hiring(self):
        from django.utils.text import slugify

        from core import workflow
        from core.letters import issue
        from people import services as people
        from talent import flows, joining, rounds, screening
        from talent.models import Agency, Application, Candidate, Interview, Job, JobDescription, Offer, Requisition, Scorecard, Verification

        r, t, me = self.rnd, self.today, self.users["recruiter"]
        Agency.objects.create(name="Sample Search Partners", contact="Contact three", fee_percent=Decimal("8.33"), agreement_end=t + DAY * 200)
        sites = ["CBE", "HSR", "HO", "PNQ", "NSK", "HO", "BLR", "HYD"]
        self.exam = {k: exams.add(k, me) for k in ("Site engineer", "Accounts executive")}
        panel = [self.site_mgr["CBE"], self.heads["PROJ"], self.heads["HR"], self.staff["hr_exec"][1]]
        for i, ((title, des, dept, skills, years), s) in enumerate(zip(T.JOBS, sites)):
            site = self.site[s]
            req = Requisition.objects.create(title=title, company=site.company, site=site, department=self.dept[dept], designation=self.desig[des], openings=r.choice([1, 2, 3]), needed_by=t + DAY * 45, budget_ctc=900000, justification="Work order growth", requested_by=self.site_mgr.get(s), status="approved", approved_on=t - DAY * 40)
            body = f"You will work at our {site.name} with an experienced team.\n\n## What you will do\n- Plan and finish daily work safely\n- Keep records up to date\n- Work with other teams\n\n## What you need\n- {years} years of experience\n- {', '.join(skills)}"
            jd = JobDescription.objects.create(title=title, designation=self.desig[des], summary=f"{title} at {site.name}", responsibilities="Plan and finish daily work safely", requirements=", ".join(skills), skills=skills, min_experience=years)
            job = Job.objects.create(requisition=req, description=jd, title=title, slug=slugify(f"{title}-{site.city}-{i + 1}"), company=site.company, site=site, department=self.dept[dept], openings=req.openings, body=body, skills=skills, min_experience=years, salary_min=350000, salary_max=900000, show_salary=i % 2 == 0, exam=self.exam.get(title), process="four_rounds" if title in self.exam else "no_exam", internal=True, external=True, status="open", posted_on=t - DAY * r.randrange(5, 60), closes_on=t + DAY * 30, recruiter=me, promotion_criteria="One year in your present role")
            for k in range(18 if self.size >= 300 else 7):
                n = i * 100 + k
                name = f"{r.choice(T.FEMALE + T.MALE)} {r.choice(T.LAST)}"
                have = r.sample(skills, r.randrange(1, len(skills) + 1))
                yrs = max(0, years + r.randrange(-2, 5))
                c = Candidate.objects.create(name=name, email=f"candidate{n}@example.com", phone=f"92000{n:05d}", location=r.choice(["Chennai", "Hosur", "Pune", "Salem"]), experience_years=yrs, current_employer="Example Works", expected_ctc=r.randrange(350, 900, 10) * 1000, notice_days=r.choice([0, 30, 60]), skills=have, source=r.choice(["careers_site", "careers_site", "referral", "agency", "job_portal"]), consent_at=timezone.now(),
                                             resume_text=T.RESUME.format(name=name, email=f"candidate{n}@example.com", phone=f"92000{n:05d}", years=yrs, title=title.lower(), skills=", ".join(have), employer="Example Works", start=2026 - yrs, work="Handled daily work and records.", degree="Diploma"))
                if c.source == "referral":
                    c.referred_by = r.choice(self.staff["hr_exec"])
                    c.save()
                stage = r.choices(["applied", "screening", "shortlisted", "interview", "onsite", "hr_interview", "selected", "rejected", "withdrawn"], [30, 15, 15, 9, 6, 5, 5, 12, 3])[0]
                if i < 3 and k == 0:
                    stage = "selected"  # three offers are shown further down
                app = Application.objects.create(job=job, candidate=c, reference=f"D{n:05d}", stage=stage, applied_on=t - DAY * r.randrange(1, 50), rejection_reason="skills" if stage == "rejected" else "", stage_since=timezone.now() - DAY * r.randrange(0, 16))
                path = [r for r, _, _ in rounds.ROUNDS if r != "exam"]
                now_at = {"interview": 0, "onsite": 1, "hr_interview": 2, "selected": 3}.get(stage)
                if now_at is not None and job.exam_id:
                    exams.sat(app, job.exam, r.randrange(5, 9), 14)
                if stage == "rejected" and k % 2:
                    app.rejection_reason = "failed_interview"
                    app.save()
                    rounds.block(app, "failed_round", f"{job}: failed interview.")
                for x, key in enumerate(path[:min(now_at + 1, 3)] if now_at is not None else []):
                    done = x < now_at
                    iv = Interview.objects.create(application=app, round=key, result="passed" if done else "", starts_at=at(t - DAY * (12 - 4 * x - r.randrange(2)), datetime.time(11), IST) if done else at(t + DAY * r.randrange(1, 6), datetime.time(r.choice([10, 12, 15])), IST), minutes=45, mode={"onsite": "in_person"}.get(key, "video"), place="Meeting room 2" if key == "onsite" else "Video call", status="completed" if done else "scheduled")
                    iv.panel.set(panel[:2])
                    if done:
                        for p in panel[:2]:
                            Scorecard.objects.create(interview=iv, interviewer=p, scores={"Knowledge": r.randrange(2, 6), "Communication": r.randrange(2, 6), "Safety": r.randrange(2, 6)}, strengths="Clear about past work", concerns="Little experience with planning tools", recommendation=r.choice(["yes", "strong_yes"]))
        self.developers(me)
        for app in Application.objects.exclude(stage="hired").select_related("candidate", "job"):
            screening.run(app, online=False)
        # Positions that were filled in the last months, by people who work here now.
        new = sorted((e for e in self.everyone if e.status == "active" and e.category.code == "STAFF"), key=lambda e: e.joined_on, reverse=True)[:6]
        for i, e in enumerate(new):
            said = min(e.joined_on, t) - DAY * (12 + i * 3)
            req = Requisition.objects.create(title=str(e.designation), company=e.company, site=e.site, department=e.department, designation=e.designation, openings=1, needed_by=e.joined_on, budget_ctc=600000, justification="Replacement", requested_by=e.manager, status="approved", approved_on=said - DAY * (24 + i * 5))
            job = Job.objects.create(requisition=req, title=req.title, slug=f"filled-{i + 1}", company=e.company, site=e.site, department=e.department, body="This position is filled.", status="filled", posted_on=req.approved_on, external=False, internal=False)
            c = Candidate.objects.create(name=e.name, email=f"joined{i}@example.com", phone=f"93000{i:05d}", source="careers_site", skills=[])
            app = Application.objects.create(job=job, candidate=c, reference=f"F{i:05d}", stage="hired", applied_on=req.approved_on + DAY * 5, selected_on=said - DAY * 4)
            o = Offer.objects.create(application=app, designation=e.designation, grade=e.grade, category=e.category, manager=e.manager, structure=self.struct["site"], annual_ctc=540000, joining_on=e.joined_on, expires_on=said + DAY * 7, status="approved")
            Offer.objects.filter(pk=o.pk).update(response="accepted", sent_at=at(said - DAY * 2, datetime.time(11), IST), responded_at=at(said, datetime.time(16), IST), accepted_name=e.name)

        from core.models import User

        picked = list(Application.objects.filter(stage="selected").select_related("job__department", "candidate").order_by("pk")[:3])
        for i, app in enumerate(picked):
            o = Offer(application=app, designation=app.job.requisition.designation, grade=app.job.requisition.designation.grade, category=self.cat["STAFF"], manager=self.site_mgr.get(app.job.site.code), structure=self.struct["site"], annual_ctc=540000, joining_on=t + DAY * 25, expires_on=t + DAY * 7)
            o.breakup = flows.breakup_rows(o.structure, o.annual_ctc)
            o.save()
            if i == 0:
                o.status = "approved"
                o.save()
                flows.move(app, "offered", me)
                flows.send_offer(o, me)
                User.objects.filter(candidate=app.candidate).delete()
                u = flows.candidate_user(app.candidate)
                u.username, u.full_name = f"{self.prefix}candidate", app.candidate.name
                u.set_password(self.password)
                u.save()
                self.users["candidate"] = u
            elif i == 1:  # accepted, and nearly ready to become a member of staff by itself
                o.status = "approved"
                o.save()
                flows.move(app, "offered", me)
                Offer.objects.filter(pk=o.pk).update(response="accepted", sent_at=timezone.now() - DAY * 3, responded_at=timezone.now() - DAY, accepted_name=app.candidate.name)
                joining.save(app.candidate, T.JOINING | {"account_holder": app.candidate.name})
                Verification.objects.create(application=app, kind="employment", contact="Example Works")
            else:
                workflow.submit("offer", o, me)
        for e in [e for e in self.everyone if e.status == "active" and not e.confirmed_on and e.category.code == "STAFF" and e.probation_end and e.probation_end > t][:6]:
            issue("probation", employee=e, user=me, extra=people.pay_now(e))
        req = Requisition.objects.create(title="Crane operator", company=self.co["VIN"], site=self.site["CBE"], department=self.dept["PROJ"], designation=self.desig["OPR"], openings=2, needed_by=t + DAY * 30, budget_ctc=360000, justification="Second crane arrives next month", requested_by=self.site_mgr["CBE"])
        workflow.submit("requisition", req, self.users["manager"])

    def growth(self):
        from org.models import Position
        from performance.learning import finish
        from performance.models import Appraisal, AwardCategory, AwardNomination, Course, EmployeeSkill, Enrolment, Goal, Kpi, Kra, Lesson, Question, ReviewCycle, Skill, Successor, TalentReview, Trainer, TrainingSession

        r, t = self.rnd, self.today
        staff = [e for e in self.everyone if e.category.code == "STAFF" and e.status == "active" and e.joined_on < t - DAY * 100]
        kpi = Kpi.objects.create(kra=Kra.objects.create(name="Delivery", description="Work finished on time and safely"), name="Milestones met on time", unit="%")
        start = month_start(add_months(t, -8))
        cycle = ReviewCycle.objects.create(name=f"Review {tax_year(t)}", kind="annual", start=start, end=add_months(start, 12) - DAY, self_due=t + DAY * 10, manager_due=t + DAY * 25, status="active", increment_guide={"5": 12, "4": 9, "3": 6, "2": 2, "1": 0})
        past = ReviewCycle.objects.create(name=f"Review {tax_year(add_months(t, -12))}", kind="annual", start=add_months(start, -12), end=start - DAY, self_due=start, manager_due=start + DAY * 15, status="closed")
        Goal.objects.bulk_create([Goal(employee=e, title=x, cycle=cycle, kpi=kpi, target=100, achieved=r.randrange(20, 100), weight=w, due=add_months(start, 11), status="agreed") for e in staff for x, w in (("Finish planned milestones on time", 50), ("Zero lost-time accidents", 30), ("Train one colleague", 20))], batch_size=1000)
        rows = []
        for e in staff:
            if e.manager_id:
                stage = r.choice(["self", "self", "manager", "manager", "calibration"])
                rows.append(Appraisal(employee=e, cycle=cycle, reviewer=e.manager, stage=stage, self_comment="" if stage == "self" else "Met most milestones. The rain delayed two of them.", self_rating=None if stage == "self" else 4))
                rows.append(Appraisal(employee=e, cycle=past, reviewer=e.manager, stage="completed", self_rating=4, manager_rating=(q := r.choice([3, 3, 4, 4, 5, 2])), final_rating=q, manager_comment="Steady work through the year.", completed_at=timezone.now() - DAY * 200))
        Appraisal.objects.bulk_create(rows, batch_size=1000)
        skills = [Skill.objects.create(name=n, kind=k) for n, k in [("Site planning", "technical"), ("Quality checks", "technical"), ("Machine setting", "technical"), ("Team leadership", "behavioural"), ("Excel", "technical")]]
        EmployeeSkill.objects.bulk_create([EmployeeSkill(employee=e, skill=s, level=r.randrange(1, 5), assessed_on=t - DAY * 60, verified=r.random() < 0.6) for e in staff for s in r.sample(skills, 2)], batch_size=1000)
        courses = {}
        for code, name, cat, must, valid, quiz, lessons in T.COURSES:
            c = courses[code] = Course.objects.create(code=code, name=name, kind="online", category=cat, mandatory=must, validity_months=valid or 0, hours=1, skill=skills[4] if code == "EXCEL" else None)
            for i, (a, b) in enumerate(lessons, 1):
                Lesson.objects.create(course=c, order=i, title=a, body=b)
            Question.objects.bulk_create([Question(course=c, text=q, options=o, answer=a) for q, o, a in quiz])
        mine = self.users["employee"].employee
        rows = []
        for e in self.everyone:
            if e.status != "active":
                continue
            for c in (courses["SAFE"], courses["POSH"]):
                done = r.random() < 0.86 and e.pk != mine.pk
                day = t - DAY * r.randrange(5, 330)
                rows.append(Enrolment(employee=e, course=c, status="approved", due=max(e.joined_on, self.first) + DAY * 30 if done else t + DAY * r.randrange(-15, 20), completed_on=max(day, e.joined_on) if done else None, expires_on=max(day, e.joined_on) + DAY * 365 if done else None, post_score=r.randrange(70, 101) if done else None, attended=done, certificate_number=f"C{e.pk:05d}{c.pk}" if done else ""))
        Enrolment.objects.bulk_create(rows, batch_size=1000)
        n = Enrolment.objects.create(employee=staff[3], course=courses["EXCEL"], status="approved", attended=True, effectiveness=4)
        finish(n)
        trainer = Trainer.objects.create(name="Internal safety trainer", employee=self.heads["EHS"], expertise="Site safety")
        TrainingSession.objects.create(course=courses["LEAD"], company=self.co["VIN"], site=self.site["HO"], trainer=trainer, start=t + DAY * 12, end=t + DAY * 13, place="Training room", seats=20, budget=25000)
        month = AwardCategory.objects.create(name="Employee of the month", frequency="monthly", criteria=[{"criterion": "Results", "weight": 50}, {"criterion": "Teamwork", "weight": 30}, {"criterion": "Safety", "weight": 20}], reward_amount=2000)
        for i in range(4):
            AwardNomination.objects.create(category=month, employee=r.choice(staff), nominated_by=self.site_mgr["CBE"], period=f"{add_months(t, -i - 1):%b %Y}", reason="Finished the deck slab two days early, with no accidents.", score=82, status="approved", announced_at=timezone.now() - DAY * (30 * i + 5))
        for code, h in self.heads.items():
            p = Position.objects.create(code=f"POS-{code}", name=f"Head of {self.dept[code].name.lower()}", company=h.company, site=h.site, department=h.department, designation=h.designation, critical=True, impact="Decisions stop without this role")
            if code not in ("SALES", "IT"):
                Successor.objects.create(position=p, employee=r.choice(staff), readiness=r.choice(["now", "1_year", "2_years"]))
        TalentReview.objects.bulk_create([TalentReview(employee=e, reviewed_on=t - DAY * 40, performance=r.randrange(1, 4), potential=r.randrange(1, 4), flight_risk=r.choice(["low", "low", "medium", "high"])) for e in r.sample(staff, min(len(staff), 40))])

    def engage(self):
        from engagement.models import Announcement, Article, Event, Suggestion, Survey, SurveyParticipation, SurveyResponse
        from people.models import Employee
        from policies.models import Policy, PolicyAcknowledgement

        r, t = self.rnd, self.today
        active = list(Employee.objects.filter(status="active").order_by("pk"))
        for code, title, cat, body in T.POLICIES:
            p = Policy.objects.create(code=code, title=title, category=cat, summary=body.splitlines()[1], body=body, effective_from=self.first, review_on=t + DAY * r.randrange(-10, 300), needs_acknowledgement=code in ("CONDUCT", "POSH", "SAFETY"), status="approved", published=True, published_at=timezone.now() - DAY * 200)
            if p.needs_acknowledgement:
                PolicyAcknowledgement.objects.bulk_create([PolicyAcknowledgement(policy=p, employee=e) for e in active if r.random() < 0.9 and (code != "CONDUCT" or e.pk != self.users["employee"].employee_id)], batch_size=1000)
        for title, cat, body, lang in T.ARTICLES:
            Article.objects.create(title=title, category=cat, body=body, language=lang, published=True)
        for title, kind, body, ago, ack in [("Rain and lightning: stop work rule", "circular", "Stop all work at height when you hear thunder. Start again only after the safety officer says so.", 2, True), ("New canteen menu at Hosur", "announcement", "The Hosur canteen has a new menu from Monday.", 5, False), ("Annual day on the last Saturday of next month", "broadcast", "Keep the date free. Details will follow.", 9, False)]:
            Announcement.objects.create(title=title, kind=kind, body=body, publish_on=t - DAY * ago, needs_acknowledgement=ack, published=True)
        qs = [{"key": "proud", "text": "I am proud to work here", "type": "scale"}, {"key": "tools", "text": "I have the tools I need", "type": "scale"}, {"key": "manager", "text": "My manager listens to me", "type": "scale"}, {"key": "change", "text": "What should we change first?", "type": "text", "required": False}]
        old = Survey.objects.create(title="Engagement survey", kind="engagement", intro="Ten questions fewer than last year.", questions=qs, anonymous=True, opens_on=t - DAY * 60, closes_on=t - DAY * 40, status="closed")
        people = r.sample(active, max(8, len(active) // 3))
        SurveyParticipation.objects.bulk_create([SurveyParticipation(survey=old, employee=e) for e in people], batch_size=1000)
        SurveyResponse.objects.bulk_create([SurveyResponse(survey=old, company=e.company, answers={"proud": r.choice([3, 4, 4, 5]), "tools": r.choice([2, 3, 4, 4, 5]), "manager": r.choice([3, 4, 4, 5, 5]), **({"change": r.choice(["More fans in the workshop", "Faster claims", "Clean drinking water at the site gate", "Earlier roster"])} if r.random() < 0.3 else {})}) for e in people], batch_size=1000)
        Survey.objects.create(title="Two-minute pulse", kind="pulse", intro="Two questions. Nobody can see who answered what.", questions=[qs[1], qs[3]], anonymous=True, opens_on=t - DAY * 2, closes_on=t + DAY * 12, status="open")
        for title, body, cat, st in [("Shade near the gate", "Workers wait in the sun during the shift change.", "workplace", "accepted"), ("Reuse shuttering boards", "Boards can be used twice if they are cleaned the same day.", "cost", "implemented"), ("Second water point", "One water point is not enough for 200 people.", "workplace", "new")]:
            Suggestion.objects.create(employee=r.choice(active), title=title, body=body, category=cat, status=st)
        Event.objects.create(title="Health check-up camp", description="Free check-up for all. Bring your ID card.", starts_at=at(t + DAY * 8, datetime.time(10), IST), place="Head office", capacity=80)

    def relations(self):
        from core.models import Role
        from relations.models import Case, CaseEntry, Ticket, TicketCategory, TicketMessage

        r, now = self.rnd, timezone.now()
        role = {x.key: x for x in Role.objects.all()}
        cats = [TicketCategory.objects.create(name=n, area=a, owner_role=role[o], respond_hours=8, resolve_hours=h) for n, a, o, h in [("Payslip question", "payroll", "payroll", 48), ("Leave or attendance", "leave", "hr_exec", 48), ("Letters and documents", "documents", "hr_exec", 72), ("Access or password", "it", "sysadmin", 24), ("Anything else", "other", "hr_exec", 72)]]
        people = [e for e in self.everyone if e.status == "active" and e.category.code == "STAFF"]
        who = {"payroll": self.users["payroll"], "hr_exec": self.users["hr_exec"], "sysadmin": self.users["sysadmin"]}
        asks = ["Overtime is missing in my payslip", "I need a salary certificate for the bank", "My leave balance looks wrong", "I cannot sign in on my phone", "How do I add my child to the medical cover?"]
        for i in range(30 if self.size >= 300 else 8):
            c, made = r.choice(cats), now - DAY * r.randrange(0, 40) - datetime.timedelta(hours=3)
            e = self.users["employee"].employee if i < 2 else r.choice(people)
            st = "open" if i < 2 else r.choice(["open", "in_progress", "resolved", "closed", "closed"])
            done = st in ("resolved", "closed")
            k = Ticket.objects.create(employee=e, category=c, subject=asks[i % 5], description=f"{asks[i % 5]}. Please check.", status=st, assignee=who[c.owner_role.key], respond_by=made + DAY / 3, resolve_by=made + DAY * 2, first_response_at=made + DAY / 8 if st != "open" else None, resolved_at=made + DAY * r.choice([1, 1, 1, 3]) if done else None, rating=r.choice([3, 4, 5]) if st == "closed" else None)
            Ticket.objects.filter(pk=k.pk).update(created_at=made)
            if st != "open":
                TicketMessage.objects.create(ticket=k, body="We are checking this and will reply today.", created_by=k.assignee)
        case = Case.objects.create(kind="grievance", title="Shift changed without notice", description="My shift was changed twice this month on the same day.", raised_by=self.users["employee"].employee, investigator=self.users["hr_exec"], status="investigating", due=self.today + DAY * 12, created_by=self.users["employee"])
        CaseEntry.objects.create(case=case, kind="statement", body="The roster shows two changes, both made on the day itself.", created_by=self.users["hr_exec"])
        Case.objects.create(kind="disciplinary", title="Repeated absence without notice", description="Absent for nine days in two months.", about=r.choice(people), status="open", due=self.today + DAY * 20, created_by=self.users["hr_head"])

    def exits(self):
        from core.errors import Problem
        from payroll import process
        from payroll.models import Settlement
        from people.models import Employee
        from separation.models import ExitCase
        from separation.resources import settlement_due
        from talent.flows import make_checklist

        r, t = self.rnd, self.today
        reasons = ["better_opportunity", "better_opportunity", "compensation", "relocation", "family", "studies", "health", "work_conditions"]
        for e in Employee.objects.filter(status="separated").order_by("pk"):
            ExitCase.objects.create(employee=e, kind="resignation", notice_given_on=e.left_on - DAY * 30, notice_days=30, requested_last_day=e.left_on, last_day=e.left_on, reason=r.choice(reasons), status="approved", completed_on=e.left_on, access_revoked_at=timezone.now(), retention_outcome="leaving")
        going = [e for e in self.everyone if e.category.code == "STAFF" and e.status == "active" and e.joined_on < t - DAY * 200 and e.pk != self.users["employee"].employee_id and e.designation.code in ("EXE", "SE", "QI", "OPR")]
        for i, e in enumerate(r.sample(going, max(3, self.size // 120))):
            last = t + DAY * (3 + i * 4)
            x = ExitCase.objects.create(employee=e, kind="resignation", notice_given_on=t - DAY * 20, notice_days=30, requested_last_day=last, last_day=last, reason=r.choice(reasons), status="approved")
            Employee.objects.filter(pk=e.pk).update(status="on_notice", left_on=last)
            make_checklist("exit_clearance", f"Exit of {e.name}", employee=e, start=last)
            if i < 2:
                s = Settlement.objects.create(exit=x, employee=e, due=settlement_due(last), prepared_by=self.users["payroll"])
                try:
                    process.calculate_settlement(s, self.users["payroll"])
                    s.save()
                except Problem as p:
                    self.say(f"Settlement of {e}: {p.message}")
        for e in [e for e in self.everyone if e.status == "active" and t - DAY * 25 < e.joined_on <= t][:8]:
            make_checklist("onboarding", f"Onboarding {e.name}", employee=e, start=e.joined_on)

    def monitor(self):
        from ai.rag import reindex_all
        from core.models import MonitoringParameter, Notification

        # Payslip messages from the year of history would only be noise.
        Notification.objects.filter(created_at__lte=timezone.now()).update(read_at=timezone.now())
        MonitoringParameter.objects.update(owner=self.users["hr_exec"], escalate_to=self.users["hr_head"])
        from analytics import kpis

        kpis.snapshot(self.today)
        reindex_all()


def run(size=300, password=None, practice=False, say=print, jobs=3):
    from django.test.utils import override_settings

    from config.celery import app
    from core.models import User
    from people.models import Employee

    if Employee.objects.exists():
        say("There are already employees here, so nothing was added.")
        return None
    d = Demo(size, password, "practice." if practice else "demo.", say, jobs)
    # Nothing leaves this process: background work runs here, and no email is sent.
    app.conf.task_always_eager, eager = True, app.conf.task_always_eager
    try:
        with override_settings(MAILERS={"default": {"BACKEND": "django.core.mail.backends.dummy.EmailBackend"}}):
            d.run()
    finally:
        app.conf.task_always_eager = eager
    assert User.objects.filter(username__startswith=d.prefix).count() >= 10
    return d
