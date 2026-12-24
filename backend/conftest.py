"""Shared test setup. Every test database gets the same system setup data as a real installation."""
import os
import pathlib
import re

os.environ.setdefault("DEBUG", "1")
os.environ.setdefault("FACE_ADAPTER", "fake")
os.environ["REDIS_URL"] = ""

import datetime  # noqa: E402
from decimal import Decimal  # noqa: E402

import pytest  # noqa: E402

HERE = pathlib.Path(__file__).parent


def fingerprint():
    """Changes when anything that shapes a fresh database changes, so a stale test database is never used."""
    import hashlib

    h = hashlib.sha256()
    for f in sorted([*HERE.glob("*/migrations/*.py"), *HERE.glob("seed/*.py")]):
        h.update(f.read_bytes())
    for f in sorted(HERE.glob("*/resources*.py")):
        h.update("".join(re.findall(r"grants\b.*|\"(?:own|team|site|scope|all):\w+\"", f.read_text())).encode())
    return h.hexdigest()[:10]


def admin_sql(sql, *args, fetch=False):
    import psycopg
    from django.db import connections

    p = connections["default"].get_connection_params()
    with psycopg.connect(host=p.get("host"), port=p.get("port"), user=p.get("user"), password=p.get("password"), dbname="postgres", autocommit=True) as c:
        cur = c.execute(sql, args or None)
        return cur.fetchall() if fetch else None


@pytest.fixture(scope="session")
def django_db_setup(request, django_db_blocker, tmp_path_factory):
    """Builds one live and one practice database per version of the code, and gives each worker a copy."""
    import fcntl
    import tempfile

    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections

    from core.db import use_db
    from seed.system import run

    worker = getattr(request.config, "workerinput", {}).get("workerid", "main")
    mark, today = fingerprint(), datetime.date.today().strftime("%m%d")
    tpl = {"default": f"hrms_tpl_{mark}", "practice": f"hrms_tpl_{mark}_{today}"}

    def connect(alias, name):
        connections[alias].close()
        settings.DATABASES[alias]["NAME"] = connections[alias].settings_dict["NAME"] = name

    with django_db_blocker.unblock(), open(pathlib.Path(tempfile.gettempdir()) / "hrms-test-db.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        have = {r[0] for r in admin_sql("SELECT datname FROM pg_database WHERE datname LIKE 'hrms_tpl_%'", fetch=True)}
        for old in have:
            if not old.startswith(tpl["default"]) or old not in (tpl["default"], tpl["practice"], tpl["default"] + "_new"):
                admin_sql(f'DROP DATABASE IF EXISTS "{old}" WITH (FORCE)')
        build = f"{tpl['default']}_new"
        if tpl["default"] not in have:
            admin_sql(f'DROP DATABASE IF EXISTS "{build}" WITH (FORCE)')
            admin_sql(f'CREATE DATABASE "{build}"')
            connect("default", build)
            call_command("migrate", database="default", interactive=False, verbosity=0)
            with use_db("default"):
                run()
            connections["default"].close()
            admin_sql(f'ALTER DATABASE "{build}" RENAME TO "{tpl["default"]}"')
        if tpl["practice"] not in have:
            admin_sql(f'DROP DATABASE IF EXISTS "{build}" WITH (FORCE)')
            admin_sql(f'CREATE DATABASE "{build}" TEMPLATE "{tpl["default"]}"')
            connect("practice", build)
            with use_db("practice"):
                call_command("seed_demo", practice=True, size=90, jobs=1, verbosity=0)
            connections["practice"].close()
            admin_sql(f'ALTER DATABASE "{build}" RENAME TO "{tpl["practice"]}"')
        for alias in tpl:
            name = f"test_hrms_{worker}{'_practice' if alias == 'practice' else ''}"
            admin_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            admin_sql(f'CREATE DATABASE "{name}" TEMPLATE "{tpl[alias]}"')
            connect(alias, name)
    yield
    with django_db_blocker.unblock():
        for alias in tpl:
            connections[alias].close()


@pytest.fixture(scope="session")
def demo_data(django_db_setup):
    """The invented group, in the practice test database."""


ROLES = ["employee", "team_lead", "manager", "dept_head", "recruiter", "hr_exec", "hr_admin", "payroll", "hr_head", "management", "chief", "site_supervisor", "sysadmin", "candidate"]


@pytest.fixture
def as_role(demo_data, db, settings):
    """A signed-in browser for each role, working on the demo data through practice mode."""
    from django.test import Client

    from core.db import use_db
    from core.models import User

    settings.ALLOWED_HOSTS = ["*"]
    live = User.objects.create_user(username="tester", full_name="Tester", password="x")

    def sign_in(role):
        with use_db("practice"):
            u = User.objects.get(username=f"practice.{role}")
        c = Client()
        c.force_login(User.objects.get(pk=live.pk))
        s = c.session
        s["practice_user"] = u.pk
        s.save()
        c.person = u
        return c

    return sign_in


@pytest.fixture(autouse=True)
def _files(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


D = datetime.date


class World:
    """A small company to test with. Monday 2 November 2026 is an ordinary working day."""

    def __init__(self):
        from org.models import Company, Department, Designation, EmployeeCategory, Grade, HolidayCalendar, Site, State
        from payroll.models import PayCycle, SalaryStructure
        from workforce.models import AttendancePolicy, LeavePolicy, LeaveType, Shift, ShiftAssignment

        self.tn = State.objects.get(code="TN")
        self.company = Company.objects.create(code="ALP", name="Alpha", legal_name="Alpha Private Limited", employee_code_prefix="ALP")
        self.other = Company.objects.create(code="BET", name="Beta", employee_code_prefix="BET")
        self.site = Site.objects.create(code="S1", name="Site one", company=self.company, state=self.tn)
        self.site2 = Site.objects.create(code="S2", name="Site two", company=self.company, state=self.tn)
        self.other_site = Site.objects.create(code="S3", name="Site three", company=self.other, state=self.tn)
        self.department = Department.objects.create(code="OPS", name="Operations")
        self.grade = Grade.objects.create(code="G1", name="Grade 1", notice_days=30, probation_months=6)
        self.designation = Designation.objects.create(code="ENG", name="Engineer", grade=self.grade)
        self.monthly = EmployeeCategory.objects.create(code="STAFF", name="Staff")
        self.daily = EmployeeCategory.objects.create(code="DAILY", name="Daily wage", pay_basis="daily")
        self.cycle = PayCycle.objects.create(code="SITE", name="1st to last day", start_day=1)
        self.corporate = PayCycle.objects.create(code="CORP", name="26th to 25th", start_day=26)
        self.structure = SalaryStructure.objects.create(name="Test", is_default=True)
        self.shift = Shift.objects.create(code="DAY", name="Day", start=datetime.time(9), end=datetime.time(18), break_minutes=60)
        self.night = Shift.objects.create(code="NIGHT", name="Night", start=datetime.time(22), end=datetime.time(6), break_minutes=0)
        self.assignment = ShiftAssignment.objects.create(shift=self.shift, start=D(2020, 1, 1), week_offs=[6])
        self.policy = AttendancePolicy.objects.create(name="Default")
        self.calendar = HolidayCalendar.objects.create(code="TN", name="Tamil Nadu")
        self.leave = LeaveType.objects.create(code="CL", name="Casual leave")
        self.leave_policy = LeavePolicy.objects.create(leave_type=self.leave, days_per_year=12, allow_negative=0)
        self.unpaid = LeaveType.objects.create(code="LWP", name="Unpaid leave", kind="unpaid", paid=False)
        LeavePolicy.objects.create(leave_type=self.unpaid, days_per_year=0, accrual="none")
        self.n = 0

    def employee(self, joined=D(2020, 1, 1), amounts=None, bank=True, **kw):
        from payroll.models import EmployeeSalary
        from people.models import BankAccount, Employee
        from people.services import open_job

        self.n += 1
        values = dict(code=f"E{self.n:03d}", first_name=f"Person{self.n}", joined_on=joined, company=self.company, site=self.site, department=self.department, designation=self.designation, grade=self.grade, category=self.monthly, pay_cycle=self.cycle,
                      pan="ABCDE1234F", uan="100000000001", esi_number="1", gender="male", birth_date=D(1990, 1, 1))
        e = Employee.objects.create(**values | kw)
        open_job(e)
        if amounts != {}:
            EmployeeSalary.objects.create(employee=e, structure=self.structure, start=joined, annual_ctc=360000, amounts=amounts or {"BASIC": "20000", "HRA": "8000", "SPECIAL": "2000"},
                                          daily_rate=Decimal((amounts or {}).get("BASIC", 0)) if (kw.get("category") or self.monthly).pay_basis == "daily" else 0)
        if bank:
            BankAccount.objects.create(employee=e, bank_name="Test Bank", account_holder=e.name, account_number="123456789012", ifsc="TEST0000001", effective_from=joined)
        return e

    def user(self, employee=None, *roles, username=None, companies=None, sites=None, everywhere=False):
        from core.models import Role, User, UserRole

        self.n += 1
        u = User.objects.create_user(username=username or f"u{self.n}", full_name=employee.name if employee else f"User {self.n}", password="pass", employee=employee)
        for key in roles or ("employee",):
            r = UserRole.objects.create(user=u, role=Role.objects.get(key=key), all_companies=everywhere or key in ("hr_head", "chief") or (key == "management" and not companies and not sites))
            r.companies.set(companies or [])
            r.sites.set(sites or [])
        return u

    def attend(self, e, start, end, absent=(), minutes=None):
        """Punches in at 09:00 and out at 18:00 on working days, then calculates attendance."""
        from core.dates import at, days
        from workforce.engine import calculate
        from workforce.models import Punch

        rows = []
        for d in days(start, end):
            if d.weekday() != 6 and d not in absent and e.joined_on <= d and (not e.left_on or d <= e.left_on):
                rows += [Punch(employee=e, at=at(d, datetime.time(h), "Asia/Kolkata"), direction=x, source="web") for h, x in ((9, "in"), (18, "out"))]
        Punch.objects.bulk_create(rows)
        calculate([e.pk], start, end)

    def run(self, start, end, cycle=None, company=None):
        from payroll.engine import calculate
        from payroll.models import PayrollRun

        run = PayrollRun.objects.create(pay_cycle=cycle or self.cycle, company=company or self.company, start=start, end=end, pay_date=end)
        return calculate(run, self.preparer)

    def lock(self, run):
        """Through the real steps, by different people. The automation rule locks the run once it is approved."""
        from payroll import process

        process.verify(run, self.preparer)
        process.approve(run, self.approver)
        run.refresh_from_db()
        assert run.status == "locked", run.status
        return run

    def pay(self, e, start, end, absent=(), **kw):
        self.attend(e, start, end, absent)
        return self.run(start, end, **kw)


@pytest.fixture
def w(db):
    x = World()
    x.preparer, x.approver = x.user(None, "payroll", everywhere=True), x.user(None, "hr_head")
    return x


def lines(run, e):
    slip = run.payslips.get(employee=e)
    out = {}
    for x in slip.lines.all():
        out[x.code] = out.get(x.code, Decimal(0)) + x.amount
    return out


@pytest.fixture
def web(settings):
    """A browser signed in as one person, on the live test database."""
    from django.test import Client

    settings.ALLOWED_HOSTS = ["*"]

    class Web(Client):
        def send(self, method, url, data=None, want=None):
            r = getattr(self, method)(f"/api/{url}", data or {}, content_type="application/json")
            body = r.json() if r.headers.get("Content-Type") == "application/json" else r.content
            assert want is None or r.status_code == want, f"{method} {url} gave {r.status_code}: {body}"
            assert want is not None or r.status_code < 400, f"{method} {url} gave {r.status_code}: {body}"
            return body

        def read(self, url, want=None):
            r = self.get(f"/api/{url}")
            body = r.json() if r.headers.get("Content-Type") == "application/json" else r.content
            assert r.status_code == (want or 200), f"{url} gave {r.status_code}: {body}"
            return body

    def sign_in(user=None):
        from core.models import User

        c = Web()
        if user:
            c.force_login(User.objects.get(pk=user.pk))
        return c

    return sign_in
