"""The public careers site: server-rendered pages, structured data, feeds, and applications."""
import json
import re
import time

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.html import escape, linebreaks
from django.utils.xmlutils import SimplerXMLGenerator
from django.views.decorators.csrf import csrf_protect

from core.automation import emit
from core.db import atomic
from core.errors import Problem
from core.models import Setting

from . import links, rounds, screening
from .flows import email_candidate, move
from .models import Application, Candidate, Job
from .resume import basic_facts, extract_text

CONSENT = "I agree that the information in this application is used to consider me for this job, is seen only by the people who hire, may be compared with the job by software that also opens the links in it, is decided on by a person, and is deleted after the period in the privacy notice unless I am hired."


def open_jobs():
    today = timezone.localdate()
    return Job.objects.filter(status="open", external=True).filter(Q(closes_on__isnull=True) | Q(closes_on__gte=today)).select_related("company", "site__state", "department").order_by("-posted_on", "-id")


def intake(job, data, source="careers_site", resume=None, user=None, referred_by=None, employee=None, channel=""):
    """One application. The same email applying twice to one job returns the first application."""
    email = str(data.get("email", "")).strip().lower()[:254]
    name = " ".join(str(data.get("name", "")).split())[:150]
    if len(name) < 2:
        raise Problem("Enter your name.", "name")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise Problem("Enter a valid email address.", "email")
    phone = re.sub(r"[^\d+]", "", str(data.get("phone", "")))[:20]
    if source == "careers_site" and len(phone) < 10:
        raise Problem("Enter a phone number with at least 10 digits.", "phone")
    if row := rounds.blocked(email, phone):
        rounds.refuse(row, job, public=user is None)
    with atomic():
        c = Candidate.objects.select_for_update().filter(email=email).first()
        if c and (old := Application.objects.filter(job=job, candidate=c).first()):
            old.repeated = True
            return old
        text = extract_text(resume) if resume else ""
        facts = basic_facts(text) if text else {}
        if not c:
            c = Candidate(name=name, email=email, source=source, created_by=user)
        c.phone, c.location = phone or c.phone, str(data.get("location", ""))[:120] or c.location
        c.consent_at = timezone.now()
        c.referred_by, c.employee = c.referred_by or referred_by, c.employee or employee
        if data.get("experience_years") or facts.get("experience_years"):
            try:
                c.experience_years = min(float(data.get("experience_years") or facts["experience_years"]), 60)
            except ValueError:
                pass
        if resume:
            c.resume, c.resume_text, c.resume_links = resume, text, links.in_resume(resume, text)
        c.save()
        if resume:
            type(resume).objects.filter(pk=resume.pk).update(owner_resource="candidates", owner_id=c.pk)
        app = Application.objects.create(job=job, candidate=c, cover_note=str(data.get("cover_note", ""))[:5000], created_by=user, channel=channel or {"careers_site": "Careers site", "referral": "Referral", "internal": "Staff job board"}.get(source, ""),
                                         answers={"name": name, "email": email, "phone": phone, "experience_years": str(data.get("experience_years") or "")[:5], "links": links.unique(re.split(r"[\s,]+", str(data.get("links", ""))[:3000]))})
    emit("applications.created", app)
    screening.queue(app)
    email_candidate(c, f"We received your application for {job.title}", f"Thank you for applying for {job.title}. Your reference is {app.reference}.\n\nSee your status at any time at {settings.SITE_URL}/careers/status with this reference and your email address.")
    return app


# ---------------------------------------------------------------- pages


def limited(request, name, most, seconds=3600):
    from core.middleware import client_ip

    key = f"careers:{name}:{client_ip(request)}"
    cache.add(key, 0, seconds)
    try:
        return cache.incr(key) > most
    except ValueError:
        return False


def base(request, **kw):
    s = Setting.objects.filter(key="careers").first()
    return {"product": settings.PRODUCT_NAME, "site_url": settings.SITE_URL, "heading": (s.value.get("title") if s else "") or "Work with us", "intro": (s.value.get("intro") if s else "") or "Open jobs across our companies, plants and project sites.", **kw}


def jobs_page(request):
    jobs = open_jobs()
    q, place, kind = (request.GET.get(k, "").strip()[:80] for k in ("q", "place", "type"))
    if q:
        for w in q.split()[:5]:
            jobs = jobs.filter(Q(title__icontains=w) | Q(body__icontains=w) | Q(department__name__icontains=w) | Q(company__name__icontains=w))
    if place:
        jobs = jobs.filter(Q(site__city__iexact=place) | Q(site__state__name__iexact=place))
    if kind in dict(Job._meta.get_field("employment_type").choices):
        jobs = jobs.filter(employment_type=kind)
    places = sorted({x for a, b in open_jobs().order_by().values_list("site__city", "site__state__name").distinct() for x in (a, b) if x})
    return render(request, "careers/list.html", base(request, jobs=jobs[:200], count=jobs.count(), q=q, place=place, kind=kind, places=places, kinds=Job._meta.get_field("employment_type").choices))


def json_ld(job):
    """JobPosting data for Google for Jobs. Values are escaped so a job text cannot close the script tag."""
    data = {"@context": "https://schema.org/", "@type": "JobPosting", "title": job.title, "description": linebreaks(escape(job.body)), "identifier": {"@type": "PropertyValue", "name": job.company.name, "value": job.slug}, "datePosted": (job.posted_on or timezone.localdate()).isoformat(),
            "employmentType": job.employment_type, "hiringOrganization": {"@type": "Organization", "name": job.company.name, "sameAs": settings.SITE_URL}, "directApply": True,
            "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress", **{k: v for k, v in (("streetAddress", job.site.address), ("addressLocality", job.site.city), ("addressRegion", job.site.state.name if job.site.state else ""), ("postalCode", job.site.pincode)) if v}, "addressCountry": "IN"}}}
    if job.closes_on:
        data["validThrough"] = f"{job.closes_on.isoformat()}T23:59:59+05:30"
    if job.show_salary and job.salary_min:
        data["baseSalary"] = {"@type": "MonetaryAmount", "currency": "INR", "value": {"@type": "QuantitativeValue", "minValue": float(job.salary_min), "maxValue": float(job.salary_max or job.salary_min), "unitText": "YEAR"}}
    if job.min_experience:
        data["experienceRequirements"] = {"@type": "OccupationalExperienceRequirements", "monthsOfExperience": int(job.min_experience * 12)}
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


FORM = signing.TimestampSigner(salt="careers-form")


@csrf_protect
def job_page(request, slug):
    job = Job.objects.select_related("company", "site__state", "department").filter(slug=slug, external=True).exclude(status="draft").first()
    if not job:
        raise Http404
    is_open = open_jobs().filter(pk=job.pk).exists()
    if not is_open:
        return render(request, "careers/closed.html", base(request, job=job), status=410)
    errors, values = {}, {}
    if request.method == "POST":
        values = {k: request.POST.get(k, "").strip() for k in ("name", "email", "phone", "location", "experience_years", "links", "cover_note")}
        try:
            app = apply(request, job, values)
        except Problem as e:
            errors = {e.field or "form": e.message}
        else:
            return redirect(f"/careers/applied?ref={app.reference}")
    r = render(request, "careers/job.html", base(request, job=job, ld=json_ld(job), errors=errors, values=values, consent=CONSENT, stamp=FORM.sign(job.slug), via=str(request.POST.get("via") or request.GET.get("from", ""))[:20]), status=422 if errors else 200)
    return r


def apply(request, job, values):
    from core.services import store_file

    if limited(request, "apply", 10):
        raise Problem("Too many applications from this connection. Try again in an hour.")
    if request.POST.get("website"):  # people never see this field, only programs fill it in
        raise Problem("Your application could not be sent. Reload the page and try again.")
    try:
        if FORM.unsign(request.POST.get("stamp", ""), max_age=60 * 60 * 6) != job.slug:
            raise signing.BadSignature
        sent = float(signing.b62_decode(request.POST["stamp"].split(":")[-2]))
    except (signing.BadSignature, IndexError, ValueError):
        raise Problem("This form has expired. Send it again.") from None
    if time.time() - sent < 3:
        raise Problem("That was very quick. Check your answers and send again.")
    if len(re.findall(r"https?://", values["cover_note"])) > 3:
        raise Problem("Your message has too many links.", "cover_note")
    if request.POST.get("consent") != "yes":
        raise Problem("Tick the box to agree before you send your application.", "consent")
    f = request.FILES.get("resume")
    if not f:
        raise Problem("Attach your resume as a PDF or Word file.", "resume")
    doc = store_file(f, None, allowed=["pdf", "docx"])
    board = channel_of(request.POST.get("via", ""))
    app = intake(job, values, resume=doc, source="job_portal" if board else "careers_site", channel=board)
    if getattr(app, "repeated", False):  # never shown on screen, because anybody can type somebody else's email address
        email_candidate(app.candidate, f"You have already applied for {job.title}", f"Your reference is {app.reference}. See your status at {settings.SITE_URL}/careers/status")
        raise Problem("This email address has already applied for this job. We have sent the reference to that address.", "email")
    return app


def channel_of(mark):
    """Each job board gets its own address, so an application shows where the person came from."""
    from core.models import Connector

    if mark == "feed":
        return "XML job feed"
    c = Connector.objects.filter(pk=mark).first() if str(mark).isdigit() else None
    return c.name[:60] if c else ""


def applied_page(request):
    return render(request, "careers/applied.html", base(request, ref=request.GET.get("ref", "")[:20]))


PUBLIC_STAGE = {"applied": "Received", "screening": "Being reviewed", "shortlisted": "Shortlisted", "assessment": "Online exam", "interview": "Interviews", "onsite": "Interviews", "hr_interview": "Interviews", "selected": "Selected", "offered": "Offer", "hired": "Hired", "rejected": "Not taken forward", "withdrawn": "Withdrawn"}
OVER = ("hired", "rejected", "withdrawn")


@csrf_protect
def status_page(request):
    found, error = None, ""
    if request.method == "POST":
        if limited(request, "status", 20):
            error = "Too many tries. Wait an hour and try again."
        else:
            found = Application.objects.select_related("job").filter(reference__iexact=request.POST.get("reference", "").strip()[:20], candidate__email__iexact=request.POST.get("email", "").strip()[:254]).first()
            error = "" if found else "No application has this reference and email address."
        if found and request.POST.get("withdraw") == "yes" and found.stage not in OVER:
            move(found, "withdrawn", None, "Withdrawn by the candidate on the careers site")
            found.refresh_from_db()
    return render(request, "careers/status.html", base(request, found=found, stage=PUBLIC_STAGE.get(found.stage, "Being reviewed") if found else "", can_withdraw=bool(found and found.stage not in OVER), error=error, posted=request.POST))


# ---------------------------------------------------------------- feeds


def sitemap(request):
    from io import StringIO

    out = StringIO()
    x = SimplerXMLGenerator(out, "utf-8")
    x.startDocument()
    x.startElement("urlset", {"xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9"})
    for url, day in [(f"{settings.SITE_URL}/careers", None), *[(f"{settings.SITE_URL}/careers/{j.slug}", j.updated_at) for j in open_jobs()]]:
        x.startElement("url", {})
        x.addQuickElement("loc", url)
        if day:
            x.addQuickElement("lastmod", day.date().isoformat())
        x.endElement("url")
    x.endElement("urlset")
    return HttpResponse(out.getvalue(), content_type="application/xml; charset=utf-8")


def cdata(v):
    return "<![CDATA[" + str(v).replace("]]>", "]]]]><![CDATA[>") + "]]>"


def feed(request):
    rows = []
    for j in open_jobs():
        f = {"title": j.title, "date": timezone.make_aware(timezone.datetime.combine(j.posted_on or timezone.localdate(), timezone.datetime.min.time())).isoformat(), "referencenumber": j.slug, "requisitionid": str(j.requisition_id or j.pk), "url": f"{settings.SITE_URL}/careers/{j.slug}?from=feed", "company": j.company.name, "sourcename": j.company.name,
             "city": j.site.city, "state": j.site.state.name if j.site.state else "", "country": "IN", "postalcode": j.site.pincode, "description": linebreaks(escape(j.body)), "jobtype": j.get_employment_type_display(), "category": j.department.name, "experience": f"{j.min_experience.normalize():f} years" if j.min_experience else ""}
        if j.show_salary and j.salary_min:
            f["salary"] = f"INR {j.salary_min:.0f}" + (f" - {j.salary_max:.0f}" if j.salary_max else "") + " per year"
        if j.closes_on:
            f["expirationdate"] = j.closes_on.isoformat()
        rows.append("<job>" + "".join(f"<{k}>{cdata(v)}</{k}>" for k, v in f.items() if v) + "</job>")
    body = f"<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<source><publisher>{cdata(settings.PRODUCT_NAME)}</publisher><publisherurl>{cdata(settings.SITE_URL)}</publisherurl><lastBuildDate>{cdata(timezone.now().isoformat())}</lastBuildDate>{''.join(rows)}</source>"
    return HttpResponse(body, content_type="application/xml; charset=utf-8")
