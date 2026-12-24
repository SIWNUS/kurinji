"""Connections to other systems. Each one is an adapter with the same three methods: test, send, and fields.

A connector counts as connected only after its test has succeeded. Nothing here scrapes a site or signs in as a person.
"""
import datetime
import hashlib
import hmac
import json
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone

from . import net
from .errors import Problem
from .models import Connector, ConnectorLog

ADAPTERS: dict[str, "Adapter"] = {}
MAX_TRIES = 6


class Adapter:
    key = label = help = ""
    group = "Integrations"
    fields: list = []  # (name, label, required)
    secret_label = ""
    events: tuple = ()

    def config(self, c):
        missing = [label for name, label, need in self.fields if need and not c.config.get(name)]
        if self.secret_label and not c.secret:
            missing.append(self.secret_label)
        if missing:
            raise Problem(f"Not connected. Still needed: {', '.join(missing)}.")
        return c.config

    def test(self, c):
        raise NotImplementedError

    def send(self, c, operation, payload):
        raise NotImplementedError


def adapter(cls):
    ADAPTERS[cls.key] = cls()
    return cls


def ok(r):
    if r.status_code >= 400:
        raise Problem(f"The other system answered {r.status_code}: {r.text[:300]}")
    return r


def token(url, c, extra=None):
    r = ok(net.request("POST", url, data={"grant_type": "client_credentials", "client_id": c.config["client_id"], "client_secret": c.secret, **(extra or {})}))
    try:
        return r.json()["access_token"]
    except (ValueError, KeyError):
        raise Problem("The other system did not return an access token.")


def job_url(job):
    return f"{settings.SITE_URL}/careers/{job.slug}"


def job_payload(job):
    return {"id": job.slug, "title": job.title, "description": job.body, "company": job.company.name, "city": job.site.city, "state": job.site.state.name if job.site.state else "", "country": "IN", "postcode": job.site.pincode,
            "url": job_url(job), "date": (job.posted_on or timezone.localdate()).isoformat(), "employment_type": job.employment_type, "salary_min": str(job.salary_min) if job.show_salary and job.salary_min else None, "salary_max": str(job.salary_max) if job.show_salary and job.salary_max else None}


# ---------------------------------------------------------------- job boards


@adapter
class GoogleJobs(Adapter):
    key, label, group = "google_jobs", "Google for Jobs", "Job boards"
    help = "No account is needed. Each job page carries JobPosting data, and the sitemap lists every open job. Submit the sitemap once in Google Search Console."
    events = ("job.open", "job.close")

    def test(self, c):
        r = ok(net.request("GET", f"{settings.SITE_URL}/careers/sitemap.xml"))
        if "<urlset" not in r.text:
            raise Problem("The sitemap is not reachable at the public address.")
        return "The sitemap is public. Google decides when it reads it."

    def send(self, c, operation, payload):
        return "The job page and sitemap are updated."


@adapter
class XmlFeed(Adapter):
    key, label, group = "xml_feed", "XML job feed", "Job boards"
    help = "Give the feed address to any job board that reads the common XML job format: /careers/jobs.xml"
    events = ("job.open", "job.close")

    def test(self, c):
        r = ok(net.request("GET", f"{settings.SITE_URL}/careers/jobs.xml"))
        if "<source" not in r.text:
            raise Problem("The feed is not reachable at the public address.")
        return "The feed is public."

    def send(self, c, operation, payload):
        return "The feed is updated."


@adapter
class IndeedSync(Adapter):
    key, label, group = "indeed", "Indeed Job Sync", "Job boards"
    help = "Needs an Indeed partner account. Ask Indeed for a client ID and secret for the Job Sync API."
    fields = [("client_id", "Client ID", True), ("source_name", "Source name agreed with Indeed", True), ("contact_name", "Contact name", False), ("contact_email", "Contact email", True)]
    secret_label = "Client secret"
    events = ("job.open", "job.close")
    TOKEN, API = "https://apis.indeed.com/oauth/v2/tokens", "https://apis.indeed.com/graphql"
    CREATE = "mutation ($input: CreateSourcedJobPostingsInput!) { jobsIngest { createSourcedJobPostings(input: $input) { results { jobPosting { sourcedPostingId } } } } }"
    EXPIRE = "mutation ($input: ExpireSourcedJobsBySourcedPostingIdInput!) { jobsIngest { expireSourcedJobsBySourcedPostingId(input: $input) { results { trackingKey } } } }"

    def token(self, c):
        self.config(c)
        return token(self.TOKEN, c, {"scope": "employer_access"})

    def test(self, c):
        self.token(c)
        return "Indeed accepted the credentials."

    def query(self, c, query, variables):
        r = ok(net.request("POST", self.API, headers={"Authorization": f"Bearer {self.token(c)}"}, json={"query": query, "variables": variables})).json()
        if r.get("errors"):
            raise Problem(f"Indeed: {r['errors'][0].get('message', 'the job was refused')}")
        return r["data"]["jobsIngest"]

    def send(self, c, operation, p):
        ids = c.config.setdefault("posted", {})
        if operation == "job.close":
            if p["id"] not in ids:
                return "This job was not on Indeed."
            self.query(c, self.EXPIRE, {"input": {"jobs": [{"sourcedPostingId": ids.pop(p["id"])}]}})
        else:
            body = {"title": p["title"], "description": p["description"], "location": {"country": p["country"], "cityRegionPostal": " ".join(x for x in (p["city"], p["state"], p["postcode"]) if x)}}
            if p["salary_min"]:
                body["salary"] = {"currency": "INR", "minimumMinor": int(float(p["salary_min"]) * 100), "maximumMinor": int(float(p["salary_max"] or p["salary_min"]) * 100), "period": "YEAR"}
            meta = {"jobPostingId": p["id"], "datePublished": p["date"], "url": p["url"], "jobSource": {"companyName": p["company"], "sourceName": c.config["source_name"], "sourceType": "Employer"},
                    "contacts": [{"contactType": ["contact"], "contactInfo": {"contactEmail": c.config["contact_email"], "contactName": c.config.get("contact_name", "")}}]}
            out = self.query(c, self.CREATE, {"input": {"jobPostings": [{"body": body, "metadata": meta}]}})["createSourcedJobPostings"]["results"][0]
            if not out.get("jobPosting"):
                raise Problem("Indeed refused this job. Check the title, description and location.")
            ids[p["id"]] = out["jobPosting"]["sourcedPostingId"]
        c.save(update_fields=["config", "updated_at"])
        return "Sent to Indeed."


@adapter
class LinkedInJobs(Adapter):
    key, label, group = "linkedin", "LinkedIn Jobs", "Job boards"
    help = "Needs LinkedIn Talent Solutions partner access. LinkedIn gives you the client ID, secret and organisation ID. LinkedIn said in late 2026 that it takes no new partners for this; ask them about Apply Connect."
    fields = [("client_id", "Client ID", True), ("organization_id", "Organisation ID", True), ("api_version", "LinkedIn API version, 202611 or later", True)]
    secret_label = "Client secret"
    events = ("job.open", "job.close")
    TOKEN, API = "https://www.linkedin.com/oauth/v2/accessToken", "https://api.linkedin.com/rest/simpleJobPostings:batchCreate"

    def config(self, c):
        super().config(c)
        if not str(c.config["api_version"]).isdigit() or int(c.config["api_version"]) < 202611:
            raise Problem("Enter LinkedIn API version 202611 or later, for example 202611. Older versions work differently.")
        return c.config

    def test(self, c):
        self.config(c)
        token(self.TOKEN, c)
        return "LinkedIn accepted the credentials."

    def send(self, c, operation, p):
        self.config(c)
        e = {"externalJobPostingId": p["id"], "jobPostingOperationType": "CLOSE" if operation == "job.close" else "CREATE"}
        if operation != "job.close":
            e |= {"integrationContext": f"urn:li:organization:{c.config['organization_id']}", "companyApplyUrl": p["url"], "title": p["title"], "description": p["description"], "location": f"{p['city']}, {p['state']}, India",
                  "listedAt": str(int(datetime.datetime.fromisoformat(p["date"]).timestamp() * 1000)), "listingType": "BASIC"}
        r = ok(net.request("POST", self.API, headers={"Authorization": f"Bearer {token(self.TOKEN, c)}", "LinkedIn-Version": str(c.config["api_version"])}, json={"elements": [e]}))
        bad = [x for x in r.json().get("elements", []) if x.get("status", 200) >= 400]
        if bad:
            raise Problem(f"LinkedIn refused the job: {json.dumps(bad[0])[:300]}")
        return "Sent to LinkedIn. It lists the job after its own checks."


@adapter
class RestBoard(Adapter):
    key, label, group = "rest", "Other job board (REST)", "Job boards"
    help = "For Naukri and other boards that give partners an API. Enter the address and fields from their partner documents. {title}, {url} and other names in the template are replaced."
    fields = [("post_url", "Address for posting a job", True), ("close_url", "Address for closing a job", False), ("test_url", "Address for the connection test", True), ("auth_header", "Header that carries the key", True), ("template", "JSON to send, with {names}", False)]
    secret_label = "API key"
    events = ("job.open", "job.close")

    def headers(self, c):
        self.config(c)
        return {c.config["auth_header"]: c.secret}

    def test(self, c):
        ok(net.request("GET", c.config.get("test_url", "") if self.config(c) else "", headers=self.headers(c)))
        return "The board accepted the key."

    def send(self, c, operation, p):
        url = c.config["post_url"] if operation == "job.open" else c.config.get("close_url")
        if not url:
            return "This board has no address for closing a job. Close it on the board."
        t = c.config.get("template") or {k: f"{{{k}}}" for k in p}
        t = json.loads(t) if isinstance(t, str) else t
        ok(net.request("POST", url, headers=self.headers(c), json=substitute(t, p)))
        return "Sent."


def substitute(t, p):
    if isinstance(t, dict):
        return {k: substitute(v, p) for k, v in t.items()}
    if isinstance(t, list):
        return [substitute(v, p) for v in t]
    if isinstance(t, str):
        for k, v in p.items():
            t = t.replace(f"{{{k}}}", str(v or ""))
    return t


@adapter
class GitHub(Adapter):
    key, label, group = "github", "GitHub", "Hiring checks"
    help = "Optional. Repositories in resumes are checked without it, up to 60 questions an hour. With a personal access token that has no permissions at all, GitHub allows 5,000."
    secret_label = "Personal access token"

    def test(self, c):
        self.config(c)
        r = ok(net.request("GET", "https://api.github.com/rate_limit", headers={"Authorization": f"Bearer {c.secret}"}))
        return f"GitHub accepted the token: {r.json()['resources']['core']['limit']} questions an hour."

    def send(self, c, operation, payload):
        return "Nothing is sent to GitHub."


def boards(job):
    """Where one job is listed, and how many people came from there."""
    from django.db.models import Count

    came = dict(job.applications.order_by().values_list("channel").annotate(n=Count("id")))
    rows = [{"name": "Careers site", "state": "live" if job.status == "open" and job.external else "off", "note": "" if job.external else "This job is not shown outside.", "came": came.pop("Careers site", 0)},
            {"name": "Staff job board", "state": "live" if job.status == "open" and job.internal else "off", "note": "", "came": came.pop("Staff job board", 0)}]
    kinds = {k for k, a in ADAPTERS.items() if a.group == "Job boards"}
    have = list(Connector.objects.filter(kind__in=kinds).order_by("name"))
    for c in have:
        log = c.logs.filter(direction="out", operation__startswith="job.", payload__id=job.slug).order_by("-id").first()
        state = "not_connected" if not c.enabled or c.status != "connected" else "not_sent" if not log else {"ok": "closed" if log.operation == "job.close" else "sent"}.get(log.status, log.status)
        rows.append({"name": c.name, "state": state, "note": log.response if log else c.last_error if state == "not_connected" else "", "came": came.pop(c.name[:60], 0)})
    rows += [{"name": ADAPTERS[k].label, "state": "not_set_up", "note": "", "came": 0} for k in ADAPTERS if k in kinds - {c.kind for c in have}]
    return rows + [{"name": k or "Added by a recruiter", "state": "", "note": "", "came": n} for k, n in came.items()]


# ---------------------------------------------------------------- webhooks


def signature(secret, stamp, body):
    return hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()


@adapter
class WebhookOut(Adapter):
    key, label = "webhook_out", "Webhook to another system"
    help = "Sends signed JSON for the events you choose, for example to an asset, safety or IT system. The receiver checks X-Signature."
    fields = [("url", "Address", True), ("events", "Events, separated by commas (empty means all)", False)]
    secret_label = "Signing secret"
    events = ("job.open", "job.close", "employee.joined", "exit.approved", "lastday.reached", "movement.approved", "asset.request")

    def post(self, c, operation, payload):
        self.config(c)
        body = json.dumps({"event": operation, "data": payload}, default=str).encode()
        stamp = str(int(timezone.now().timestamp()))
        return ok(net.request("POST", c.config["url"], content=body, headers={"Content-Type": "application/json", "X-Timestamp": stamp, "X-Signature": signature(c.secret, stamp, body)}))

    def test(self, c):
        self.post(c, "ping", {"product": settings.PRODUCT_NAME})
        return "The receiver answered."

    def send(self, c, operation, payload):
        return f"Delivered ({self.post(c, operation, payload).status_code})."


@adapter
class WebhookIn(Adapter):
    key, label = "webhook_in", "Webhook from another system"
    help = "Receives signed JSON: attendance punches from biometric devices, or applications from a job board. Send it to the address shown, signed with the secret."
    fields = [("purpose", "What it sends: punches or applications", True)]
    secret_label = "Signing secret"

    def test(self, c):
        self.config(c)
        if c.config["purpose"] not in INBOUND:
            raise Problem(f"The purpose must be one of: {', '.join(INBOUND)}.")
        if not c.logs.filter(direction="in", status="ok").exists():
            raise Problem("Ready, but nothing valid has arrived yet. Send a test message from the other system.")
        return "Messages are arriving."


def inbound_punches(data, channel=""):
    """[{code, at (ISO 8601 with offset), id, device, direction}]. The id makes a repeated message harmless."""
    from django.utils.dateparse import parse_datetime

    from people.models import Employee
    from workforce import engine
    from workforce.models import Punch

    from .dates import DAY

    rows = data.get("punches", [])
    if not isinstance(rows, list) or len(rows) > 5000:
        raise Problem("Send up to 5,000 punches at a time in “punches”.")
    people = {e.code: e for e in Employee.objects.filter(code__in={str(r.get("code")) for r in rows}).select_related("site")}
    new, bad, touched = 0, [], {}
    for i, r in enumerate(rows):
        e, at = people.get(str(r.get("code"))), parse_datetime(str(r.get("at", "")))
        if not e or not at or timezone.is_naive(at) or not r.get("id"):
            bad.append({"row": i, "error": "Unknown code" if not e else "Needs an id, and a time with an offset"})
            continue
        direction = r.get("direction") if r.get("direction") in ("in", "out") else "auto"
        p, made = Punch.objects.get_or_create(client_id=f"dev:{r.get('device', '')}:{r['id']}"[:80], defaults=dict(employee=e, at=at, direction=direction, source="biometric", site=e.site))
        if made:
            new += 1
            d = at.date()
            lo, hi = touched.get(e, (d, d))
            touched[e] = (min(lo, d), max(hi, d))
    for e, (lo, hi) in touched.items():
        engine.recalculate(e, lo - DAY, min(hi + DAY, timezone.localdate()))
    return {"accepted": new, "repeated": len(rows) - new - len(bad), "errors": bad[:100]}


def inbound_resume(r):
    """{"name": "resume.pdf", "data": base64}. The same checks as on the careers site."""
    import base64
    import binascii

    from django.core.files.base import ContentFile

    from .services import store_file

    if not isinstance(r, dict) or not r.get("data"):
        return None
    try:
        raw = base64.b64decode(str(r["data"]), validate=True)
    except binascii.Error:
        raise Problem("The resume is not valid base64.", "resume") from None
    return store_file(ContentFile(raw, name=str(r.get("name") or "resume.pdf")[-100:]), None, allowed=["pdf", "docx"])


def inbound_applications(data, channel=""):
    from talent.careers import intake
    from talent.models import Job

    job = Job.objects.filter(slug=str(data.get("job")), status="open", external=True).first()
    if not job:
        raise Problem("This job is not open.")
    if not data.get("consent"):
        raise Problem("The candidate's consent is required.")
    links = data.get("links") or ""
    app = intake(job, {**{k: data.get(k, "") for k in ("name", "email", "phone", "location", "experience_years", "cover_note")}, "links": " ".join(map(str, links)) if isinstance(links, list) else links}, source="job_portal", resume=inbound_resume(data.get("resume")), channel=channel)
    return {"reference": app.reference}


INBOUND = {"punches": inbound_punches, "applications": inbound_applications}


def receive(connector_id, headers, body):
    c = Connector.objects.filter(pk=connector_id, kind="webhook_in", enabled=True).first()
    if not c or not c.secret:
        raise Problem("Not found.", code=404)
    stamp, given = headers.get("X-Timestamp", ""), headers.get("X-Signature", "")
    if not stamp.isdigit() or abs(timezone.now().timestamp() - int(stamp)) > 300 or not hmac.compare_digest(signature(c.secret, stamp, body), given):
        ConnectorLog.objects.create(connector=c, direction="in", operation=c.config.get("purpose", ""), status="failed", response="Wrong signature or time")
        raise Problem("The signature or timestamp is wrong.", code=401)
    try:
        data = json.loads(body)
        result = INBOUND[c.config["purpose"]](data if isinstance(data, dict) else {}, c.name[:60])
    except (ValueError, KeyError):
        raise Problem("The body is not valid JSON, or the connector has no purpose set.")
    ConnectorLog.objects.create(connector=c, direction="in", operation=c.config["purpose"], status="ok", response=json.dumps(result)[:2000])
    return result


# ---------------------------------------------------------------- finance


@adapter
class AccountingRest(Adapter):
    key, label, group = "accounting", "Accounting system (REST)", "Finance"
    help = "Posts the salary journal as JSON: company, date, and lines with account, cost centre, debit and credit."
    fields = [("url", "Address for journals", True), ("test_url", "Address for the connection test", True), ("auth_header", "Header that carries the key", True)]
    secret_label = "API key"
    events = ("journal",)

    def test(self, c):
        self.config(c)
        ok(net.request("GET", c.config["test_url"], headers={c.config["auth_header"]: c.secret}))
        return "The accounting system accepted the key."

    def send(self, c, operation, p):
        self.config(c)
        ok(net.request("POST", c.config["url"], headers={c.config["auth_header"]: c.secret}, json=p))
        return "Sent to accounts."


@adapter
class Tally(Adapter):
    key, label, group = "tally", "Tally", "Finance"
    help = "Posts the salary journal to Tally's XML server. Tally usually runs on the office network, so the server administrator must allow internal addresses."
    fields = [("url", "Tally server address, such as http://10.0.0.5:9000", True), ("tally_company", "Company name in Tally", True)]
    events = ("journal",)

    def test(self, c):
        self.config(c)
        r = ok(net.request("POST", c.config["url"], content="<ENVELOPE><HEADER><TALLYREQUEST>Export Data</TALLYREQUEST></HEADER><BODY><EXPORTDATA><REQUESTDESC><REPORTNAME>List of Companies</REPORTNAME></REQUESTDESC></EXPORTDATA></BODY></ENVELOPE>"))
        if "ENVELOPE" not in r.text.upper():
            raise Problem("Something answered, but it was not Tally.")
        return "Tally answered."

    def send(self, c, operation, p):
        self.config(c)
        r = ok(net.request("POST", c.config["url"], content=tally_xml(c.config["tally_company"], p).encode()))
        if "<CREATED>1" not in r.text.replace(" ", ""):
            raise Problem(f"Tally did not create the voucher: {r.text[:300]}")
        return "Sent to Tally."


def tally_xml(company, p):
    rows = []
    for x in p["lines"]:
        dr = float(x.get("debit") or 0)
        amount = -dr if dr else float(x.get("credit") or 0)
        rows.append(f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(str(x['account']))}</LEDGERNAME><ISDEEMEDPOSITIVE>{'Yes' if dr else 'No'}</ISDEEMEDPOSITIVE><AMOUNT>{amount:.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>")
    return (f"<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME><STATICVARIABLES><SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY></STATICVARIABLES></REQUESTDESC>"
            f"<REQUESTDATA><TALLYMESSAGE><VOUCHER VCHTYPE=\"Journal\" ACTION=\"Create\"><DATE>{p['date'].replace('-', '')}</DATE><VOUCHERTYPENAME>Journal</VOUCHERTYPENAME>{''.join(rows)}</VOUCHER></TALLYMESSAGE></REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")


# ---------------------------------------------------------------- running them


def test(c):
    try:
        text = ADAPTERS[c.kind].test(c)
        c.status, c.last_error = "connected", ""
    except Exception as e:
        text = e.message if isinstance(e, Problem) else f"No connection: {type(e).__name__}"
        c.status, c.last_error = ("not_connected" if text.startswith("Not connected") else "error"), text
    c.last_checked = timezone.now()
    c.save()
    return {"ok": c.status == "connected", "detail": text}


def deliver(c, operation, payload, log=None):
    log = log or ConnectorLog(connector=c, operation=operation, payload=payload, attempts=0)
    log.attempts += 1
    try:
        log.response, log.status, log.next_retry = str(ADAPTERS[c.kind].send(c, operation, payload))[:2000], "ok", None
    except Exception as e:
        log.response = (e.message if isinstance(e, Problem) else type(e).__name__)[:2000]
        log.status = "given_up" if log.attempts >= MAX_TRIES else "retrying"
        log.next_retry = None if log.status == "given_up" else timezone.now() + datetime.timedelta(minutes=5 * 2 ** log.attempts)
        c.last_error = log.response
        Connector.objects.filter(pk=c.pk).update(last_error=log.response)
    log.save()
    return log


def targets(operation):
    for c in Connector.objects.filter(enabled=True, status="connected"):
        a = ADAPTERS.get(c.kind)
        chosen = [x.strip() for x in str(c.config.get("events", "")).split(",") if x.strip()]
        if a and operation in a.events and (not chosen or operation in chosen):
            yield c


def broadcast(operation, payload):
    """Sends to every connected system that listens for this. Practice mode never reaches the outside."""
    from .db import in_practice, on_commit
    from .tasks import deliver_later

    if in_practice():
        return 0
    ids = [c.pk for c in targets(operation)]
    for pk in ids:
        # Every job board gets its own address, so the application shows where the person came from.
        mine = {**payload, "url": f"{payload['url']}?from={pk}"} if operation.startswith("job.") else payload
        on_commit(lambda pk=pk, mine=mine: deliver_later.delay(pk, operation, mine))
    return len(ids)


def publish_job(job, close=False):
    n = broadcast("job.close" if close else "job.open", job_payload(job)) if job.external else 0
    return f"It was sent to {n} connected job boards." if n else "It is on the careers site. No job board is connected." if job.external else ""


def send(kind, operation, payload, optional=False):
    c = next((c for c in targets(operation)), None)
    from .db import in_practice

    if in_practice():
        return "Practice mode does not send anything outside."
    if not c:
        if optional:
            return "No accounting system is connected, so enter it by hand or import the file."
        raise Problem("No connected system can take this.")
    log = deliver(c, operation, payload)
    return log.response if log.status == "ok" else f"It could not be delivered yet and will be retried: {log.response}"


def retry_due():
    n = 0
    for log in ConnectorLog.objects.filter(status="retrying", next_retry__lte=timezone.now()).select_related("connector")[:200]:
        if log.connector.enabled:
            deliver(log.connector, log.operation, log.payload, log)
            n += 1
    return n


# ---------------------------------------------------------------- reading images


@adapter
class GoogleVision(Adapter):
    key, label, group = "google_vision", "Google Cloud Vision", "Reading images"
    help = "Reads text in photos. Used only if an administrator allows pictures to be sent outside, under AI settings."
    secret_label = "API key"

    def test(self, c):
        self.config(c)
        r = net.request("POST", "https://vision.googleapis.com/v1/images:annotate", headers={"X-Goog-Api-Key": c.secret or ""}, json={"requests": []})
        if r.status_code in (401, 403) or "API_KEY_INVALID" in r.text:
            raise Problem("Google refused this key.")
        return "The key is accepted."

    def send(self, c, operation, payload):
        raise Problem("This connection only reads images.")
