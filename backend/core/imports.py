"""Excel and CSV import: template, column mapping, a dry run that changes nothing, then commit.

A row is matched to an existing record by its natural key, so importing the same file twice makes no duplicates.
"""
import csv
import datetime
import difflib
import io
import re
from decimal import Decimal, InvalidOperation

from django.db import models
from django.utils import timezone

from . import exports, services
from .access import Access
from .context import audit_muted
from .db import atomic
from .errors import Problem
from .fields import EncryptedField
from .resources import BY_MODEL, REGISTRY

MAX_ROWS = 20000
DATE_FORMATS = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%d-%m-%y", "%d/%m/%y", "%d-%b-%y", "%d %b %y", "%Y/%m/%d", "%b %d, %Y", "%d.%m.%y"]


class RowError(Exception):
    def __init__(self, message, column=""):
        super().__init__(message)
        self.message, self.column = message, column


class Rollback(Exception):
    pass


# ---------------------------------------------------------------- reading values people really type


def parse_date(v, order="dmy"):
    """Accepts real Excel dates, Excel serial numbers and the usual written forms. Day comes first, as in India."""
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    s = re.sub(r"\s+", " ", str(v).strip())
    if re.fullmatch(r"\d{5}(\.0+)?", s):
        return datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(s)))
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    s = re.sub(r"[ T]\d{1,2}:\d{2}(:\d{2})?$", "", s)
    formats = [f.replace("%d/%m", "%m/%d").replace("%d-%m", "%m-%d") for f in DATE_FORMATS] if order == "mdy" else DATE_FORMATS
    for f in formats:
        try:
            d = datetime.datetime.strptime(s, f).date()
        except ValueError:
            continue
        if not 1900 <= d.year <= 2100:
            break
        return d
    raise RowError(f"“{v}” is not a date we can read. Write it as 31-12-2026.")


def parse_number(v):
    s = re.sub(r"[₹,\s]|Rs\.?|INR", "", str(v), flags=re.I)
    try:
        n = Decimal(s)
    except InvalidOperation:
        raise RowError(f"“{v}” is not a number.")
    if not n.is_finite():
        raise RowError(f"“{v}” is not a number.")
    return n


def parse_bool(v):
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "on"):
        return True
    if s in ("0", "false", "no", "n", "off", ""):
        return False
    raise RowError(f"“{v}” should be Yes or No.")


def parse_time(v):
    if isinstance(v, datetime.datetime):
        return v.time()
    if isinstance(v, datetime.time):
        return v
    s = str(v).strip().upper().replace(".", ":")
    for f in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M%p"):
        try:
            return datetime.datetime.strptime(s, f).time()
        except ValueError:
            pass
    raise RowError(f"“{v}” is not a time. Write it as 09:30.")


def text(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


# ---------------------------------------------------------------- finding linked records


class Finder:
    """Looks up linked records once and remembers them, inside what the person may see."""

    def __init__(self, access):
        self.access, self.cache = access, {}

    def table(self, model):
        if model not in self.cache:
            r = BY_MODEL.get(model)
            qs = model.objects.all() if r is None or r.lookup else self.access.filter(r)
            names = {f.name for f in model._meta.fields}
            t, seen = {}, set()
            for f in ("code", "key", "number", "username", "email", "name", "title", "full_name"):
                if f in names:
                    for pk, v in qs.order_by("pk").values_list("pk", f):
                        k = str(v or "").strip().lower()
                        if not k:
                            continue
                        if t.get(k, pk) != pk:
                            seen.add(k) if f not in ("code", "key") else None
                        t.setdefault(k, pk)
            self.cache[model] = (t, seen)
        return self.cache[model]

    def find(self, model, value, column):
        t, twice = self.table(model)
        k = text(value).lower()
        if k in twice:
            raise RowError(f"“{value}” matches more than one record. Use the code instead.", column)
        if k not in t:
            near = difflib.get_close_matches(k, t, 1, 0.75)
            raise RowError(f"“{value}” was not found in {model._meta.verbose_name_plural}." + (f" Did you mean “{near[0]}”?" if near else " Add it first, or correct the spelling."), column)
        return t[k]

    def added(self, obj):
        if type(obj) in self.cache:
            t, _ = self.cache[type(obj)]
            for f in ("code", "key", "name", "title"):
                if getattr(obj, f, None):
                    t.setdefault(str(getattr(obj, f)).strip().lower(), obj.pk)


# ---------------------------------------------------------------- what can be imported


class Column:
    def __init__(self, name, label, required=False, kind="text", help="", sample=""):
        self.name, self.label, self.required, self.kind, self.help, self.sample = name, label, required, kind, help, sample

    def meta(self):
        return {"name": self.name, "label": self.label, "required": self.required, "type": self.kind, "help": self.help, "sample": self.sample}


SAMPLES = {"date": "31-12-2026", "money": "25000", "number": "1.5", "int": "10", "bool": "Yes", "time": "09:30", "datetime": "31-12-2026 09:30"}


class ResourceImport:
    """Any resource with a natural key and the import permission."""

    def __init__(self, r):
        from .serializers import serializer_for

        self.r, self.key, self.label = r, r.key, r.label_plural
        self.writable = set(serializer_for(r.key).Meta.fields) - set(serializer_for(r.key).Meta.read_only_fields)

    def columns(self):
        out = []
        for n in self.r.field_names:
            f = self.r.fields[n]
            if n not in self.writable or (f.is_relation and f.related_model._meta.label == "core.Document"):
                continue
            m = self.r.field_meta(n)
            sample = SAMPLES.get(m["type"], "")
            if m["type"] == "choice":
                sample = m["options"][0][1]
            help_ = m["help"]
            if m["type"] == "link":
                help_ = f"Code or name. {help_}".strip()
            elif m["type"] == "choice":
                help_ = "One of: " + ", ".join(o[1] for o in m["options"])
            out.append(Column(n, m["label"], m["required"], m["type"], help_, sample))
        return out

    def value(self, name, raw, finder, order):
        f = self.r.fields[name]
        if f.many_to_many:
            return [finder.find(f.related_model, x, name) for x in str(raw).split(",") if x.strip()]
        if f.is_relation:
            return finder.find(f.related_model, raw, name)
        if f.choices:
            k = text(raw).lower()
            for key, label in f.choices:
                if k in (str(key).lower(), str(label).lower()):
                    return key
            raise RowError(f"“{raw}” is not one of: {', '.join(str(x[1]) for x in f.choices if x[0] != '')}.", name)
        if isinstance(f, models.DateTimeField):
            v = raw if isinstance(raw, datetime.datetime) else None
            if v is None:
                a, _, b = text(raw).rpartition(" ")
                v = datetime.datetime.combine(parse_date(a or b, order), parse_time(b) if a else datetime.time())
            return v.replace(tzinfo=timezone.get_fixed_timezone(330)).isoformat()
        if isinstance(f, models.DateField):
            return parse_date(raw, order).isoformat()
        if isinstance(f, models.TimeField):
            return parse_time(raw).isoformat()
        if isinstance(f, models.BooleanField):
            return parse_bool(raw)
        if isinstance(f, (models.DecimalField, models.IntegerField)):
            n = parse_number(raw)
            if isinstance(f, models.IntegerField):
                if n != n.to_integral_value():
                    raise RowError(f"“{raw}” should be a whole number.", name)
                return int(n)
            return str(n.quantize(Decimal(1).scaleb(-f.decimal_places)))
        if isinstance(f, models.JSONField):
            import json

            s = str(raw).strip()
            if s[:1] in "[{":
                try:
                    return json.loads(s)
                except ValueError:
                    raise RowError("This is not valid JSON.", name)
            return [x.strip() for x in s.split(",") if x.strip()] if f.default is list else s
        s = text(raw)
        if isinstance(f, EncryptedField) or name in ("phone", "ifsc"):
            s = s.replace(" ", "").upper() if name in ("pan", "ifsc") else s.replace(" ", "")
        return s

    def match(self, data, user):
        """The existing record this row is about, by natural key."""
        keys = self.r.natural_key
        if not keys or any(data.get(k) in (None, "") for k in keys):
            return None
        q = {}
        for k in keys:
            f = self.r.fields[k]
            q[f"{k}__iexact" if isinstance(f, models.CharField) and not f.choices else k] = data[k]
        obj = self.r.model.objects.filter(**q).first()
        if obj and not Access.of(user).filter(self.r, "import").filter(pk=obj.pk).exists():
            raise RowError("This record already exists in a company or site that is not assigned to you.")
        return obj

    def identity(self, data):
        return tuple(str(data.get(k, "")).lower() for k in self.r.natural_key) if self.r.natural_key else None

    def row(self, data, user, finder):
        obj = self.match(data, user)
        if obj is None:
            obj = services.save(self.r, user, data, submit=False, action="import")
            finder.added(obj)
            return "created"
        diff = {k: v for k, v in data.items() if same(self.r.fields[k], obj, k) != norm(v)}
        if not diff:
            return "unchanged"
        if not self.r.editable:
            raise RowError(f"A record already exists with a different {', '.join(diff).replace('_', ' ')}. Change it on screen instead.")
        services.save(self.r, user, diff, obj, action="import")
        return "updated"


def norm(v):
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, Decimal)) or isinstance(v, str) and re.fullmatch(r"-?\d+(\.\d+)?", v):
        return str(Decimal(str(v)).normalize())
    return str(v if v is not None else "").strip()


def same(f, obj, name):
    if f.many_to_many:
        return norm(sorted(getattr(obj, name).values_list("pk", flat=True)))
    v = getattr(obj, f.attname)
    if isinstance(v, (datetime.date, datetime.time)):
        return v.isoformat()
    return norm(v)


class Special:
    """An import that writes through a service instead of one table."""

    key = label = perm = ""

    def __init__(self, columns, run, identity):
        self._columns, self.run, self._identity = columns, run, identity

    def columns(self):
        return self._columns

    def value(self, name, raw, finder, order):
        from payroll.models import LoanType
        from people.models import Employee
        from workforce.models import LeaveType

        kind = next(c.kind for c in self._columns if c.name == name)
        if kind == "link":
            return finder.find({"employee": Employee, "leave_type": LeaveType, "type": LoanType}[name], raw, name)
        return {"date": lambda: parse_date(raw, order), "money": lambda: parse_number(raw), "number": lambda: parse_number(raw), "int": lambda: int(parse_number(raw)), "time": lambda: parse_time(raw)}.get(kind, lambda: text(raw))()

    def identity(self, data):
        return tuple(str(data.get(k)) for k in self._identity)

    def row(self, data, user, finder):
        from people.models import Employee

        e = Access.of(user).employees(self.perm, "import").filter(pk=data["employee"]).first()
        if not e:
            raise RowError("This person is not in your companies or sites.", "employee")
        return self.run(Employee.objects.select_related("site", "company").get(pk=e.pk), data, user)


def special(key, label, perm, columns, identity):
    def wrap(fn):
        s = Special(columns, fn, identity)
        s.key, s.label, s.perm = key, label, perm
        SPECIAL[key] = s
        return fn
    return wrap


SPECIAL: dict[str, Special] = {}
EMP = Column("employee", "Employee code", True, "link", "The employee code", "KH00001")


@special("opening-leave", "Opening leave balances", "leave-ledger", [EMP, Column("leave_type", "Leave type", True, "link", "Code or name", "EL"), Column("days", "Days", True, "number", "", "12.5"), Column("date", "As on", True, "date", "", "01-01-2026")], ("employee", "leave_type"))
def _opening_leave(e, d, user):
    from workforce.models import LeaveLedger

    ref = "opening"
    old = LeaveLedger.objects.filter(employee=e, leave_type=d["leave_type"], kind="opening", reference=ref).first()
    if old:
        if old.days == d["days"]:
            return "unchanged"
        raise RowError(f"The opening balance is already {old.days.normalize():f}. Use “Adjust a balance” to change it, so the history stays clear.", "days")
    LeaveLedger.objects.create(employee=e, leave_type_id=d["leave_type"], date=d["date"], kind="opening", days=d["days"], reference=ref, note="Imported opening balance", created_by=user)
    return "created"


@special("attendance", "Attendance", "attendance-days", [EMP, Column("date", "Date", True, "date", "", "01-12-2026"), Column("in", "In", False, "time", "", "09:00"), Column("out", "Out", False, "time", "An out time before the in time counts as the next morning", "18:00"),
                                                          Column("status", "Status", False, "text", "Only for days without times: P, A, HD, L, H, WO", "P")], ("employee", "date"))
def _attendance(e, d, user):
    from workforce import engine
    from workforce.models import AttendanceDay, Punch

    from .dates import DAY, at

    old = AttendanceDay.objects.filter(employee=e, date=d["date"]).first()
    if d["date"] < e.joined_on or (e.left_on and d["date"] > e.left_on):
        raise RowError("This person was not employed on this date.", "date")
    if d.get("in") or d.get("out"):
        a = at(d["date"], d["in"], e.site.timezone) if d.get("in") else None
        b = at(d["date"], d["out"], e.site.timezone) if d.get("out") else None
        if a and b and b <= a:
            b += DAY
        new = 0
        for when, name in ((a, "in"), (b, "out")):
            if when:
                p, made = Punch.objects.get_or_create(client_id=f"imp:{e.pk}:{d['date']}:{name}", defaults=dict(employee=e, at=when, direction=name, source="import", site=e.site))
                if not made and p.at != when:
                    raise RowError(f"A different {name} time was already imported for this day. Use an attendance correction.", name)
                new += made
        if new:
            engine.recalculate(e, d["date"], d["date"], user)
        return "created" if new else "unchanged"
    codes = {"p": ("present", 1), "a": ("absent", 0), "hd": ("half_day", "0.5"), "l": ("leave", 1), "h": ("holiday", 1), "wo": ("week_off", 1)}
    s = codes.get(str(d.get("status", "")).lower())
    if not s:
        raise RowError("Enter an in or out time, or a status: P, A, HD, L, H or WO.", "status")
    if old and old.frozen:
        if old.status == s[0]:
            return "unchanged"
        raise RowError("This day is already final. Use an attendance correction.", "date")
    pay = Decimal(str(s[1]))
    # A day given only as a status has no punches behind it, so it is stored as final history.
    AttendanceDay.objects.update_or_create(employee=e, date=d["date"], defaults=dict(status=s[0], payable=pay, lop=1 - pay, frozen=True, note="Imported"))
    return "updated" if old else "created"


@special("opening-loans", "Loans already running", "loans", [EMP, Column("type", "Loan type", True, "link", "Name", "Salary advance"), Column("outstanding", "Balance still owed", True, "money", "", "18000"), Column("emi", "Monthly recovery", True, "money", "", "3000"), Column("start", "First recovery here", True, "date", "", "01-01-2027"),
                                                       Column("amount", "Original amount", False, "money", "", "36000"), Column("reference", "Your loan number", True, "text", "Used to avoid importing it twice", "LN-104")], ("employee", "reference"))
def _loans(e, d, user):
    from payroll import process
    from payroll.models import Loan, LoanEntry

    if d["outstanding"] <= 0 or d["emi"] <= 0:
        raise RowError("The balance and the monthly recovery must be above zero.", "outstanding")
    if Loan.objects.filter(employee=e, disbursement_reference=f"import:{d['reference']}").exists():
        return "unchanged"
    n = int((d["outstanding"] / d["emi"]).to_integral_value(rounding="ROUND_CEILING"))
    rows, left = [], d["outstanding"]
    from .dates import add_months

    for i in range(n):
        pay = min(d["emi"], left)
        left -= pay
        rows.append({"due": add_months(d["start"], i).isoformat(), "amount": str(pay), "interest": "0", "balance": str(left)})
    loan = Loan.objects.create(employee=e, type_id=d["type"], amount=d.get("amount") or d["outstanding"], instalments=n, emi=d["emi"], start_recovery=d["start"], purpose="Imported balance", status="approved", disbursed_on=timezone.localdate(), disbursement_reference=f"import:{d['reference']}", schedule=rows, created_by=user)
    LoanEntry.objects.create(loan=loan, date=timezone.localdate(), kind="disbursed", amount=d["outstanding"], note="Balance brought forward", created_by=user)
    assert process.outstanding(loan) == d["outstanding"]
    return "created"


def importer(key, user):
    access = Access.of(user)
    if key in SPECIAL:
        if not access.can(SPECIAL[key].perm, "import"):
            raise Problem("You do not have permission to import this.", code=403)
        return SPECIAL[key]
    r = REGISTRY.get(key)
    if not r or not r.creatable or not access.can(r, "import"):
        raise Problem("You do not have permission to import this.", code=403)
    return ResourceImport(r)


def available(user):
    access = Access.of(user)
    out = [{"key": s.key, "label": s.label, "module": "Opening balances"} for s in SPECIAL.values() if access.can(s.perm, "import")]
    from .resources import MODULES

    names = dict(MODULES)
    return out + [{"key": r.key, "label": r.label_plural, "module": names.get(r.module, r.module)} for r in REGISTRY.values() if r.creatable and access.can(r, "import")]


def template(key, user):
    imp = importer(key, user)
    cols = imp.columns()
    return exports.xlsx_bytes("", [], [], sheets=[("Data", [c.label + (" *" if c.required else "") for c in cols], [[c.sample for c in cols]]), ("Notes", ["Column", "Required", "Type", "What to enter"], [[c.label, "Yes" if c.required else "No", c.kind, c.help] for c in cols])])


# ---------------------------------------------------------------- the job


def read(upload):
    name = upload.name.lower()
    if name.endswith(".csv"):
        raw = upload.read()
        try:
            data = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            data = raw.decode("cp1252", "replace")
        rows = list(csv.reader(io.StringIO(data)))
    elif name.endswith(".xlsx"):
        from openpyxl import load_workbook

        try:
            wb = load_workbook(upload, read_only=True, data_only=True)
        except Exception:
            raise Problem("This file could not be read as an Excel workbook. Save it again as .xlsx.", "file")
        rows = []
        for r in wb.worksheets[0].iter_rows(values_only=True):
            rows.append(list(r))
            if len(rows) > MAX_ROWS + 20:
                break
    else:
        raise Problem("Upload an .xlsx or .csv file.", "file")
    rows = [(i, r) for i, r in enumerate(rows, 1) if any(v not in (None, "") for v in r)]
    if not rows:
        raise Problem("The file is empty.", "file")
    # Many sheets start with a title. The header is the first row that has the most filled cells.
    top = max(range(min(10, len(rows))), key=lambda i: (sum(v not in (None, "") for v in rows[i][1]), -i))
    heads = [text(v) if v not in (None, "") else f"Column {i + 1}" for i, v in enumerate(rows[top][1])]
    body = rows[top + 1:]
    if len(body) > MAX_ROWS:
        raise Problem(f"Import up to {MAX_ROWS:,} rows at a time.", "file")
    if not body:
        raise Problem("There are headings but no rows under them.", "file")
    # The last value of each row is its row number in the file, so an error points at the row Excel shows.
    return heads, [[*(store(v) for v in (list(r) + [None] * len(heads))[:len(heads)]), n] for n, r in body]


def store(v):
    if isinstance(v, datetime.datetime):
        return v.isoformat(" ") if v.time() != datetime.time() else v.date().isoformat()
    if isinstance(v, (datetime.date, datetime.time)):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def simplify(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


ALIASES = {"employee": ["empcode", "employeecode", "empid", "employeeid", "ecode", "staffno", "tokenno"], "code": ["empcode", "employeecode", "empid", "employeeid", "ecode", "id"], "first_name": ["name", "employeename", "empname", "fullname"], "joined_on": ["doj", "dateofjoining", "joiningdate"],
           "birth_date": ["dob", "dateofbirth", "birthdate"], "pan": ["panno", "pannumber"], "uan": ["uanno", "uannumber"], "phone": ["mobile", "mobileno", "contactno", "phoneno"], "gender": ["sex"], "department": ["dept"], "site": ["location", "branch", "plant"], "designation": ["position", "role"],
           "manager": ["reportingto", "reportingmanager", "supervisor"], "annual_ctc": ["ctc", "yearlyctc", "annualctc"], "start": ["effectivefrom", "from", "wef"], "account_number": ["accountno", "bankaccount", "acno"], "ifsc": ["ifsccode"], "days": ["balance", "openingbalance"], "in": ["intime", "punchin"], "out": ["outtime", "punchout"]}


def suggest(imp, heads):
    """Guesses which column is which. The person can change every guess."""
    out, left = {}, {simplify(h): h for h in heads}
    for c in imp.columns():
        for k in [simplify(c.label), simplify(c.name), *ALIASES.get(c.name, [])]:
            if k in left:
                out[c.name] = left.pop(k)
                break
    return out


def process(job, user, commit=False, progress=None):
    """Runs every row for real, each in its own savepoint. A dry run then rolls everything back."""
    imp = importer(job.kind, user)
    cols = {c.name: c for c in imp.columns()}
    index = {h: i for i, h in enumerate(job.headers)}
    mapping = {k: index[h] for k, h in job.mapping.items() if h in index and k in cols}
    missing = [c.label for c in cols.values() if c.required and c.name not in mapping and c.name not in job.options.get("fixed", {})]
    if missing:
        raise Problem(f"Match a column for: {', '.join(missing)}.", "mapping")
    order = job.options.get("date_order", "dmy")
    result, errors, seen = {"created": 0, "updated": 0, "unchanged": 0, "failed": 0}, [], {}
    try:
        with atomic(), audit_muted():
            finder = Finder(Access.of(user))
            for i, raw in enumerate(job.rows, 1):
                n = raw[-1]
                try:
                    data = {}
                    for name, col in mapping.items():
                        v = raw[col]
                        if v is None or str(v).strip() in ("", "-", "NA", "N/A", "NULL", "null", "#N/A"):
                            if cols[name].required:
                                raise RowError(f"{cols[name].label} is missing.", name)
                            continue
                        try:
                            data[name] = imp.value(name, v, finder, order)
                        except RowError as e:
                            e.column = e.column or name
                            raise
                    for name, v in job.options.get("fixed", {}).items():
                        if name in cols and name not in data and v not in (None, ""):
                            data[name] = imp.value(name, v, finder, order)
                    key = imp.identity(data)
                    if key and all(key):
                        if key in seen:
                            raise RowError(f"The same record is also on row {seen[key]}. Keep only one of them.")
                        seen[key] = n
                    with atomic():
                        result[imp.row(data, user, finder)] += 1
                except (RowError, Problem) as e:
                    result["failed"] += 1
                    column = getattr(e, "column", None) or getattr(e, "field", None) or ""
                    errors.append({"row": n, "column": cols[column].label if column in cols else column, "error": e.message, "value": str(raw[mapping[column]]) if column in mapping else ""})
                except Exception as e:
                    result["failed"] += 1
                    errors.append({"row": n, "column": "", "error": explain(e), "value": ""})
                if progress and i % 50 == 0:
                    progress(i)
            if not commit or errors and not job.options.get("skip_errors"):
                raise Rollback
    except Rollback:
        pass
    return result, errors


def explain(e):
    from django.db import IntegrityError
    from rest_framework.exceptions import ValidationError

    if isinstance(e, ValidationError):
        d = e.detail
        if isinstance(d, dict):
            return "; ".join(f"{k.replace('_', ' ')}: {v[0] if isinstance(v, list) else v}" for k, v in d.items())
        return "; ".join(map(str, d))
    if isinstance(e, IntegrityError):
        return "A record with the same details already exists."
    import logging

    logging.getLogger(__name__).exception("Import row failed")
    return "This row could not be saved. Check its values."
