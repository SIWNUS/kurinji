from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.fields import EncryptedField, Qty, choices
from core.models import Base, Requestable


class AttendancePolicy(Base):
    name = models.CharField(max_length=100)
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True)
    site = models.ForeignKey("org.Site", models.CASCADE, null=True, blank=True)
    category = models.ForeignKey("org.EmployeeCategory", models.CASCADE, null=True, blank=True)
    late_grace_minutes = models.PositiveIntegerField(default=10)
    early_grace_minutes = models.PositiveIntegerField(default=10)
    half_day_minutes = models.PositiveIntegerField(default=240, help_text="Work at least this long for half a day.")
    full_day_minutes = models.PositiveIntegerField(default=420, help_text="Work at least this long for a full day.")
    late_count_half_day = models.PositiveIntegerField(default=0, help_text="Every so many late arrivals in a period cost half a day. 0 turns this off.")
    duplicate_window_minutes = models.PositiveIntegerField(default=2)
    overtime_after_minutes = models.PositiveIntegerField(default=30, help_text="Overtime counts only past this many extra minutes.")
    overtime_rate = Qty(default=2)
    holiday_overtime_rate = Qty(default=2)
    overtime_needs_approval = models.BooleanField(default=True)
    max_week_hours = Qty(default=48)
    max_quarter_overtime = Qty(default=125)
    min_rest_hours = Qty(default=8)
    web_punch = models.BooleanField(default=True)
    require_location = models.BooleanField(default=False)
    unpaid_break = models.BooleanField(default=True, help_text="Take the shift's break off working time when no break was punched.")


class Shift(Base):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=80)
    start = models.TimeField()
    end = models.TimeField(help_text="Earlier than the start means it ends the next day.")
    break_minutes = models.PositiveIntegerField(default=30)
    allowance = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text="Paid for each day worked on this shift.")
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True)
    active = models.BooleanField(default=True)

    @property
    def crosses_midnight(self):
        return self.end <= self.start


class ShiftAssignment(Base):
    """A default shift and week-off from a date. Roster entries override it day by day."""

    employee = models.ForeignKey("people.Employee", models.CASCADE, null=True, blank=True, related_name="shift_assignments")
    department = models.ForeignKey("org.Department", models.CASCADE, null=True, blank=True)
    site = models.ForeignKey("org.Site", models.CASCADE, null=True, blank=True)
    shift = models.ForeignKey(Shift, models.PROTECT)
    start = models.DateField()
    end = models.DateField(null=True, blank=True)
    week_offs = models.JSONField(default=list, help_text="0 is Monday and 6 is Sunday.")

    def __str__(self):
        return f"{self.shift} from {self.start}"


class RotationPlan(Base):
    name = models.CharField(max_length=100)
    site = models.ForeignKey("org.Site", models.CASCADE)
    pattern = models.JSONField(default=list, help_text="Shift codes in order, one per block. OFF is a week-off.")
    block_days = models.PositiveIntegerField(default=7)
    start = models.DateField()
    employees: models.ManyToManyField = models.ManyToManyField("people.Employee", blank=True)
    active = models.BooleanField(default=True)


class RosterEntry(Base):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="roster")
    date = models.DateField(db_index=True)
    shift = models.ForeignKey(Shift, models.PROTECT, null=True, blank=True)
    week_off = models.BooleanField(default=False)
    published = models.BooleanField(default=True)

    class Meta(Base.Meta):
        unique_together = [("employee", "date")]

    def __str__(self):
        return f"{self.employee} {self.date}"


class ShiftRequest(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10, choices=choices("change", "swap"), default="change")
    date = models.DateField()
    shift = models.ForeignKey(Shift, models.PROTECT, null=True, blank=True, help_text="The shift you want.")
    swap_with = models.ForeignKey("people.Employee", models.CASCADE, null=True, blank=True, related_name="+")
    reason = models.TextField(blank=True)

    def __str__(self):
        return f"Shift {self.kind} for {self.employee} on {self.date}"


class Punch(models.Model):
    """Raw punches are never edited. Corrections add new punches or mark one as ignored."""

    AUDIT = False
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="punches")
    at = models.DateTimeField(db_index=True)
    direction = models.CharField(max_length=10, choices=[("in", "In"), ("out", "Out"), ("break_out", "Break start"), ("break_in", "Break end"), ("auto", "Automatic"), ("seen", "Seen by a camera")], default="auto")
    source = models.CharField(max_length=20, choices=choices("web", "mobile", "kiosk", "camera", "biometric", "import", "regularisation"))
    site = models.ForeignKey("org.Site", models.SET_NULL, null=True, blank=True)
    client_id = models.CharField(max_length=80, unique=True, null=True, blank=True, help_text="Set by the device, so a repeated sync is ignored.")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    distance_m = models.PositiveIntegerField(null=True, blank=True)
    outside_fence = models.BooleanField(default=False)
    photo = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    match_score = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    verified_by = models.ForeignKey("core.User", models.SET_NULL, null=True, blank=True, related_name="+")
    ignored = models.BooleanField(default=False)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at", "id"]
        indexes = [models.Index(fields=["employee", "at"])]


DAY_STATUS = [("present", "Present"), ("half_day", "Half day"), ("absent", "Absent"), ("leave", "Leave"), ("half_leave", "Half day leave"),
              ("holiday", "Holiday"), ("week_off", "Week-off"), ("on_duty", "On duty"), ("wfh", "Work from home"), ("not_employed", "Not employed")]


class AttendanceDay(models.Model):
    """The calculated result for one person on one day. Recalculated until the period is frozen."""

    AUDIT = False
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="days")
    date = models.DateField(db_index=True)
    shift = models.ForeignKey(Shift, models.SET_NULL, null=True)
    status = models.CharField(max_length=15, choices=DAY_STATUS, db_index=True)
    first_in = models.DateTimeField(null=True)
    last_out = models.DateTimeField(null=True)
    worked_minutes = models.PositiveIntegerField(default=0)
    break_minutes = models.PositiveIntegerField(default=0)
    late_minutes = models.PositiveIntegerField(default=0)
    early_minutes = models.PositiveIntegerField(default=0)
    overtime_minutes = models.PositiveIntegerField(default=0)
    payable = models.DecimalField(max_digits=3, decimal_places=2, default=0)
    lop = models.DecimalField(max_digits=3, decimal_places=2, default=0)
    exception = models.CharField(max_length=30, blank=True, choices=choices("missing_in", "missing_out", "outside_fence", "short_rest", "no_shift"), db_index=True)
    note = models.CharField(max_length=200, blank=True)
    frozen = models.BooleanField(default=False)
    calculated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date"]
        unique_together = [("employee", "date")]
        indexes = [models.Index(fields=["date", "status"])]

    def __str__(self):
        return f"{self.employee_id} {self.date} {self.status}"


class Regularisation(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    date = models.DateField()
    in_at = models.DateTimeField(null=True, blank=True)
    out_at = models.DateTimeField(null=True, blank=True)
    reason = models.TextField()
    original = models.JSONField(default=dict, editable=False)
    late = models.BooleanField(default=False, editable=False, help_text="Raised after the period was locked, so it is paid as an arrear.")

    def __str__(self):
        return f"Attendance correction for {self.employee} on {self.date}"


class OutdoorRequest(Requestable):
    """On duty, work from home and gate pass."""

    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20, choices=[("on_duty", "On duty"), ("wfh", "Work from home"), ("gate_pass", "Gate pass")])
    start = models.DateField()
    end = models.DateField()
    from_time = models.TimeField(null=True, blank=True)
    to_time = models.TimeField(null=True, blank=True)
    place = models.CharField(max_length=200, blank=True)
    purpose = models.TextField()

    def __str__(self):
        return f"{self.get_kind_display()} for {self.employee}"


class OvertimeRequest(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    date = models.DateField()
    hours = Qty(help_text="Hours asked for.")
    approved_hours = Qty(null=True, blank=True)
    worked_hours = Qty(null=True, blank=True, editable=False)
    treat_as = models.CharField(max_length=10, choices=[("pay", "Overtime pay"), ("comp_off", "Compensatory off")], default="pay")
    reason = models.TextField()
    paid_in = models.ForeignKey("payroll.PayrollRun", models.SET_NULL, null=True, blank=True, editable=False, related_name="+")

    def __str__(self):
        return f"Overtime for {self.employee} on {self.date}"


class AttendancePeriod(Base):
    """Freezing a period stops attendance from changing after payroll has used it."""

    pay_cycle = models.ForeignKey("payroll.PayCycle", models.CASCADE)
    company = models.ForeignKey("org.Company", models.CASCADE)
    start = models.DateField()
    end = models.DateField()
    frozen = models.BooleanField(default=False)
    frozen_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta(Base.Meta):
        unique_together = [("pay_cycle", "company", "start")]

    def __str__(self):
        return f"{self.company} {self.start} to {self.end}"


# ---------------------------------------------------------------- leave


class LeaveType(Base):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=80)
    paid = models.BooleanField(default=True)
    kind = models.CharField(max_length=20, choices=choices("regular", "comp_off", "maternity", "paternity", "unpaid"), default="regular")
    colour = models.CharField(max_length=9, default="#5b5bd6")
    active = models.BooleanField(default=True)


class LeavePolicy(Base):
    """The most specific match wins: site, then state, company, category."""

    leave_type = models.ForeignKey(LeaveType, models.CASCADE, related_name="policies")
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True)
    state = models.ForeignKey("org.State", models.CASCADE, null=True, blank=True)
    site = models.ForeignKey("org.Site", models.CASCADE, null=True, blank=True)
    category = models.ForeignKey("org.EmployeeCategory", models.CASCADE, null=True, blank=True)
    gender = models.CharField(max_length=10, choices=choices("female", "male"), blank=True)
    days_per_year = Qty()
    accrual = models.CharField(max_length=10, choices=choices("yearly", "monthly", "none"), default="monthly")
    min_service_days = models.PositiveIntegerField(default=0)
    max_balance = Qty(null=True, blank=True)
    allow_half_day = models.BooleanField(default=True)
    allow_negative = Qty(help_text="How far below zero the balance may go.")
    sandwich = models.BooleanField(default=False, help_text="Count holidays and week-offs that fall inside the leave.")
    max_consecutive = models.PositiveIntegerField(default=0)
    notice_days = models.PositiveIntegerField(default=0)
    document_after_days = models.PositiveIntegerField(default=0)
    carry_forward_max = Qty()
    carry_forward_expiry_months = models.PositiveIntegerField(default=0, help_text="0 means carried days do not expire.")
    encash_max = Qty(help_text="Days that can be encashed at year end or exit.")
    comp_off_expiry_days = models.PositiveIntegerField(default=60)

    def __str__(self):
        return f"{self.leave_type} policy {self.pk}"


class LeaveLedger(Base):
    """Append-only. The balance is always the sum of these rows."""

    KINDS = choices("opening", "accrual", "taken", "cancelled", "adjustment", "carry_forward", "lapsed", "encashed", "comp_off", "expired")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="leave_ledger")
    leave_type = models.ForeignKey(LeaveType, models.PROTECT)
    date = models.DateField(db_index=True)
    kind = models.CharField(max_length=20, choices=KINDS)
    days = Qty()
    expires_on = models.DateField(null=True, blank=True)
    request = models.ForeignKey("workforce.LeaveRequest", models.SET_NULL, null=True, blank=True, related_name="ledger")
    reference = models.CharField(max_length=80, blank=True, db_index=True)
    note = models.CharField(max_length=250, blank=True)

    class Meta(Base.Meta):
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["employee", "leave_type"])]

    def __str__(self):
        return f"{self.kind} {self.days}"


class LeaveRequest(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="leave_requests")
    leave_type = models.ForeignKey(LeaveType, models.PROTECT)
    start = models.DateField(db_index=True)
    end = models.DateField(db_index=True)
    half = models.CharField(max_length=10, choices=[("", "Full days"), ("start", "Half day on the first day"), ("end", "Half day on the last day")], blank=True, default="")
    days = Qty(editable=False)
    reason = models.TextField(blank=True)
    document = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    counted_dates = models.JSONField(default=dict, editable=False)
    late = models.BooleanField(default=False, editable=False)

    def __str__(self):
        when = f"{self.end:%d %b %Y}" if self.start == self.end else f"{self.start:%d %b} to {self.end:%d %b %Y}"
        return f"{self.leave_type.name} for {self.employee}, {when}"


class LeaveEncashment(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    leave_type = models.ForeignKey(LeaveType, models.PROTECT)
    days = Qty()
    paid_in = models.ForeignKey("payroll.PayrollRun", models.SET_NULL, null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.days} days encashment for {self.employee}"


# ---------------------------------------------------------------- shared phone and devices


class KioskDevice(Base):
    name = models.CharField(max_length=100)
    site = models.ForeignKey("org.Site", models.CASCADE)
    token_hash = models.CharField(max_length=64, editable=False)
    activated_by = models.ForeignKey("core.User", models.SET_NULL, null=True, related_name="+", editable=False)
    last_seen = models.DateTimeField(null=True, blank=True, editable=False)
    active = models.BooleanField(default=True)


class Camera(Base):
    """A network camera at a gate. The program behind `manage.py watch_cameras` reads its RTSP stream."""

    name = models.CharField(max_length=100)
    site = models.ForeignKey("org.Site", models.CASCADE)
    address = models.CharField(max_length=300, help_text="For example rtsp://192.168.1.20:554/stream1. The camera's manual gives the last part.")
    username = models.CharField("user name", max_length=100, blank=True)
    password = EncryptedField(blank=True, default="")
    direction = models.CharField(max_length=10, choices=[("in", "People coming in"), ("out", "People going out"), ("seen", "Both ways")], default="seen", help_text="With one camera for both ways, the first time a person is seen counts as in and the last as out.")
    gap_minutes = models.PositiveSmallIntegerField("minutes between records", default=10, validators=[MinValueValidator(1), MaxValueValidator(240)], help_text="The same person is recorded again only after this many minutes.")
    active = models.BooleanField("in use", default=True)
    status = models.CharField(max_length=10, choices=[("waiting", "Not started"), ("online", "Watching"), ("offline", "No picture")], default="waiting", editable=False)
    last_seen = models.DateTimeField(null=True, blank=True, editable=False)
    last_error = models.CharField(max_length=200, blank=True, editable=False)
    lost_at = models.DateTimeField(null=True, blank=True, editable=False)
    told_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["site", "name"]

    def __str__(self):
        return self.name


class FaceTemplate(Base):
    employee = models.OneToOneField("people.Employee", models.CASCADE, related_name="face")
    adapter = models.CharField(max_length=30)
    data = EncryptedField()
    consent_at = models.DateTimeField()
    consent_text = models.TextField()
    cameras = models.BooleanField(default=False, help_text="The worker also agreed to be recognised by the cameras at the gate.")
    consent_witness = models.ForeignKey("core.User", models.SET_NULL, null=True, related_name="+")


class KioskReview(Base):
    """An uncertain match, waiting for the supervisor to decide."""

    device = models.ForeignKey(KioskDevice, models.CASCADE, null=True, blank=True)
    camera = models.ForeignKey(Camera, models.CASCADE, null=True, blank=True)
    site = models.ForeignKey("org.Site", models.CASCADE)
    at = models.DateTimeField()
    client_id = models.CharField(max_length=80, unique=True)
    direction = models.CharField(max_length=10, default="auto")
    photo = models.ForeignKey("core.Document", models.SET_NULL, null=True, related_name="+")
    claimed_code = models.CharField(max_length=30, blank=True)
    suggestion = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+")
    score = models.DecimalField(max_digits=5, decimal_places=4, null=True)
    reason = models.CharField(max_length=120)
    status = models.CharField(max_length=10, choices=choices("open", "accepted", "rejected"), default="open")
    employee = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+", editable=False)
    decided_by = models.ForeignKey("core.User", models.SET_NULL, null=True, related_name="+", editable=False)

    def __str__(self):
        return f"{self.reason} at {self.at:%d %b %H:%M}"
