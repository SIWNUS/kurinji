"""Screens that are not one table: who am I, approvals, notifications, search, permissions, reports, imports, help."""
import datetime

from django.conf import settings
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.views import APIView

from . import audit, exports, imports, menus, reports, services, workflow
from .access import ACTIONS, FIELD_CLASSES, PSEUDO, Access
from .automation import ACTIONS as AUTOMATED
from .automation import RECIPIENTS, TRIGGERS
from .conditions import OPS
from .db import in_practice
from .errors import Problem
from .forms import FILLS
from .models import APPROVERS, SCOPES, Guide, ImportJob, Notification, PushSubscription, Role, RolePermission, SetupTask, WorkflowTask
from .resources import MODULES, REGISTRY, low
from .views_auth import docs

MODULE = dict(MODULES)


def need(user, resource, action="view"):
    a = Access.of(user)
    if not a.can(resource, action):
        raise Problem("You do not have permission to do this.", code=403)
    return a


def staff(user):
    a = Access.of(user)
    if not [r for r in a.roles if r != "candidate"]:
        raise Problem("This is for members of staff.", code=403)
    return a


class Me(APIView):
    @docs("me", "The signed-in person, their roles, menus and counts", tag="Me")
    def get(self, request):
        from ai.service import ready

        u, access = request.user, Access.of(request.user)
        roles = [r for r in menus.ORDER if r in access.roles] + [r for r in access.roles if r not in menus.ORDER]
        names = dict(Role.objects.filter(key__in=roles).values_list("key", "name"))
        e = u.employee
        return Response({
            "id": u.pk, "name": u.full_name, "username": u.username, "email": u.email, "language": u.language, "mfa": u.mfa_enabled, "must_change_password": u.must_change_password, "preferences": u.preferences,
            "employee": {"id": e.pk, "code": e.code, "name": e.name, "photo": e.photo_id, "site": str(e.site), "site_id": e.site_id, "designation": str(e.designation or ""), "manager": e.manager.name if e.manager else None} if e else None,
            "candidate": u.candidate_id, "roles": [{"key": r, "name": names.get(r, r), "menu": (m := menus.menu(r, access)), "quick": menus.quick(r, m)} for r in roles],
            "can": {k: sorted({a for (res, a) in access.grants if res == k}) for k in sorted({res for res, _ in access.grants})},
            "resources": {r.key: {"label": r.label, "plural": r.label_plural, "module": MODULE.get(r.module, r.module), "nav": r.nav} for r in REGISTRY.values() if access.can(r)},
            "counts": counts(u), "practice": in_practice(), "ai": ready(u, "chat"), "today": services.today(), "product": settings.PRODUCT_NAME})

    @docs("me_update", "Change your language and preferences", {"language": s.CharField(required=False), "preferences": s.DictField(required=False)}, tag="Me")
    def patch(self, request):
        u, d = request.user, request.data
        if "language" in d:
            if d["language"] not in ("en", "ta", "hi"):
                raise Problem("Choose English, Tamil or Hindi.", "language")
            u.language = d["language"]
        if "preferences" in d:
            allowed = {"notify", "theme", "role", "ai_model", "tour", "density"}
            if not isinstance(d["preferences"], dict) or set(d["preferences"]) - allowed or len(str(d["preferences"])) > 2000:
                raise Problem("These preferences are not valid.", "preferences")
            u.preferences = {**u.preferences, **d["preferences"]}
        u.save()
        return Response({"language": u.language, "preferences": u.preferences})


def counts(u):
    from .models import ChecklistItem

    return {"approvals": workflow.inbox(u).count(), "notifications": Notification.objects.filter(user=u, read_at__isnull=True).count(), "tasks": ChecklistItem.objects.filter(assignee=u, status="open").count()}


class Counts(APIView):
    @docs("me_counts", "Numbers shown on the bell, inbox and task icons", tag="Me")
    def get(self, request):
        return Response(counts(request.user))


# ---------------------------------------------------------------- approvals


def task_out(t):
    i = t.instance
    kind = workflow.KINDS.get(i.key)
    r = REGISTRY[i.resource]
    editable = []
    if kind and kind.fields:
        obj = workflow.target(i)
        editable = [{**r.field_meta(n), "value": getattr(obj, n)} for n in kind.fields]
    return {"id": t.pk, "key": i.key, "kind": kind.label if kind else i.key, "title": i.title, "summary": i.summary if isinstance(i.summary, list) else [list(x) for x in i.summary.items()], "requester": str(i.requester or "System"), "about": i.subject.name if i.subject else "", "step": t.name, "note": t.note,
            "due_at": t.due_at, "overdue": bool(t.due_at and t.due_at < timezone.now()), "asked_at": i.created_at, "resource": i.resource, "object": i.object_id, "fields": editable, "steps": workflow.timeline(i.resource, i.object_id)[0]["steps"] if i else []}


class Approvals(APIView):
    @docs("approvals", "Everything waiting for this person's decision", tag="Approvals")
    def get(self, request):
        qs = workflow.inbox(request.user)
        if request.GET.get("key"):
            qs = qs.filter(instance__key=request.GET["key"])
        rows = list(qs[:200])
        kinds: dict[str, int] = {}
        for k in workflow.inbox(request.user).values_list("instance__key", flat=True):
            kinds[k] = kinds.get(k, 0) + 1
        return Response({"count": sum(kinds.values()), "kinds": [{"key": k, "label": workflow.KINDS[k].label if k in workflow.KINDS else k, "count": n} for k, n in sorted(kinds.items())], "results": [task_out(t) for t in rows]})


class Decide(APIView):
    @docs("approval_decide", "Approve, return or reject one request", {"decision": s.ChoiceField(["approved", "returned", "rejected"]), "comment": s.CharField(required=False), "values": s.DictField(required=False)}, tag="Approvals")
    def post(self, request, pk):
        if not WorkflowTask.objects.filter(pk=pk).exists() or not workflow.inbox(request.user).filter(pk=pk).exists():
            t = WorkflowTask.objects.filter(pk=pk).select_related("instance").first()
            mine = t and (t.instance.requester_id == request.user.pk or (request.user.employee_id and t.instance.subject_id == request.user.employee_id))
            if mine:
                raise Problem("You cannot approve your own request.", code=403)
            raise Http404
        inst = workflow.act(pk, request.user, request.data.get("decision"), str(request.data.get("comment") or ""), request.data.get("values"))
        return Response({"detail": {"approved": "Approved.", "returned": "Sent back.", "rejected": "Rejected."}[request.data["decision"]], "status": inst.status})


class DecideMany(APIView):
    @docs("approvals_decide_many", "Approve several requests at once", {"ids": s.ListField(child=s.IntegerField())}, tag="Approvals")
    def post(self, request):
        ids = [int(i) for i in request.data.get("ids", []) if str(i).isdigit()][:200]
        mine = set(workflow.inbox(request.user).values_list("pk", flat=True))
        done, failed = 0, []
        for i in ids:
            try:
                if i not in mine:
                    raise Problem("This request is not assigned to you.")
                workflow.act(i, request.user, "approved")
                done += 1
            except Problem as e:
                failed.append({"id": i, "error": e.message})
        return Response({"done": done, "failed": failed, "detail": f"{done} approved." + (f" {len(failed)} could not be approved." if failed else "")})


# ---------------------------------------------------------------- notifications and push


class Notifications(APIView):
    @docs("notifications", "This person's notifications", tag="Me")
    def get(self, request):
        qs = Notification.objects.filter(user=request.user)
        if request.GET.get("unread"):
            qs = qs.filter(read_at__isnull=True)
        return Response({"unread": qs.filter(read_at__isnull=True).count(), "results": [{"id": n.pk, "title": n.title, "body": n.body, "url": n.url, "category": n.category, "at": n.created_at, "read": bool(n.read_at)} for n in qs[:100]]})

    @docs("notifications_read", "Mark as read", {"ids": s.ListField(child=s.IntegerField(), required=False)}, tag="Me")
    def post(self, request):
        qs = Notification.objects.filter(user=request.user, read_at__isnull=True)
        if request.data.get("ids"):
            qs = qs.filter(pk__in=[i for i in request.data["ids"] if str(i).isdigit()])
        return Response({"read": qs.update(read_at=timezone.now())})


class Push(APIView):
    @docs("push_subscribe", "Turn on browser notifications on this device", {"endpoint": s.CharField(), "keys": s.DictField()}, tag="Me")
    def post(self, request):
        from .net import check_url

        endpoint, keys = str(request.data.get("endpoint", ""))[:1000], request.data.get("keys")
        if not isinstance(keys, dict) or not {"p256dh", "auth"} <= set(keys):
            raise Problem("This browser did not give a valid subscription.")
        check_url(endpoint)
        PushSubscription.objects.update_or_create(endpoint=endpoint, defaults={"user": request.user, "keys": {k: str(keys[k])[:300] for k in ("p256dh", "auth")}})
        return Response({"detail": "Notifications are on for this device."})

    @docs("push_unsubscribe", "Turn off browser notifications on this device", {"endpoint": s.CharField()}, tag="Me")
    def delete(self, request):
        PushSubscription.objects.filter(user=request.user, endpoint=str(request.data.get("endpoint", ""))).delete()
        return Response(status=204)


# ---------------------------------------------------------------- search and directory

SEARCHED = {"employees": 6, "candidates": 5, "jobs": 5, "applications": 4, "policies": 5, "articles": 5, "announcements": 3, "tickets": 4, "letters": 4, "courses": 3, "contractors": 3, "work-orders": 3, "sites": 3, "departments": 3, "forms": 3, "reports": 4, "users": 4, "guides": 0}


class Search(APIView):
    @docs("search", "Search every kind of record this person may see", tag="Search")
    def get(self, request):
        q, access = request.GET.get("q", "").strip()[:80], Access.of(request.user)
        if len(q) < 2:
            return Response({"results": []})
        out = []
        for key, n in SEARCHED.items():
            r = REGISTRY[key]
            if n and access.can(r) and r.search:
                url = {"policies": "/policies/{}", "articles": "/help/{}", "announcements": "/announcements/{}", "tickets": "/helpdesk/{}", "letters": "/letter/{}", "reports": "/reports/{}", "employees": "/people/{}"}.get(key, f"/r/{key}/{{}}")
                out += [{"kind": r.label, "label": str(o), "url": url.format(o.pk)} for o in access.filter(r).filter(services.search_q(r, q))[:n]]
        if [r for r in access.roles if r != "candidate"] and not access.beyond_own("employees", "view"):
            out += [{"kind": "Colleague", "label": f"{e.name}, {e.designation or ''}", "url": f"/directory?q={e.code}"} for e in directory(q)[:6]]
        return Response({"results": out[:50]})


def directory(q=""):
    from people.models import Employee

    qs = Employee.objects.filter(status__in=["active", "on_notice"]).select_related("designation", "department", "site", "company", "photo").order_by("first_name", "last_name")
    if q:
        for w in q.split()[:5]:
            qs = qs.filter(Q(search__icontains=w) | Q(designation__name__icontains=w) | Q(department__name__icontains=w) | Q(site__name__icontains=w))
    return qs


class Directory(APIView):
    @docs("directory", "Names, jobs and work contact details of colleagues", tag="People")
    def get(self, request):
        staff(request.user)
        qs = directory(request.GET.get("q", ""))
        for k in ("site", "department", "company"):
            if request.GET.get(k, "").isdigit():
                qs = qs.filter(**{k: request.GET[k]})
        from .api import page_params

        page, size = page_params(request)
        return Response({"count": qs.count(), "page": page, "page_size": size, "results": [{"id": e.pk, "code": e.code, "name": e.name, "designation": str(e.designation or ""), "department": str(e.department or ""), "site": str(e.site), "email": e.work_email, "photo": e.photo_id} for e in qs[(page - 1) * size:page * size]]})


class OrgChart(APIView):
    @docs("org_chart", "Who reports to whom, one level at a time", tag="People")
    def get(self, request):
        from django.db.models import Count

        from people.models import Employee

        access = staff(request.user)
        live = Q(status__in=["active", "on_notice"])
        qs = Employee.objects.filter(live).select_related("designation", "site").annotate(n=Count("reports", filter=Q(reports__status__in=["active", "on_notice"])))
        me, root = access.employee_id, request.GET.get("under")
        if root and root.isdigit():
            rows = qs.filter(manager=root)
        elif request.GET.get("mine") and me:
            up, e = [], Employee.objects.filter(pk=me).first()
            while e and e.pk not in up:
                up.append(e.pk)
                e = e.manager
            rows = sorted(qs.filter(pk__in=up), key=lambda x: -up.index(x.pk))
        else:
            rows = qs.filter(Q(manager__isnull=True) | ~Q(manager__status__in=["active", "on_notice"]), n__gt=0)
        return Response([{"id": e.pk, "name": e.name, "code": e.code, "designation": str(e.designation or ""), "site": str(e.site), "reports": e.n, "photo": e.photo_id} for e in rows[:500]])


# ---------------------------------------------------------------- permission matrix


class Permissions(APIView):
    @docs("permissions", "The permission matrix", tag="Administration")
    def get(self, request):
        access = need(request.user, "permissions")
        rows = [{"key": r.key, "label": r.label_plural, "module": MODULE.get(r.module, r.module), "actions": list(actions_of(r))} for r in REGISTRY.values()]
        rows += [{"key": p["key"], "label": p["label"], "module": MODULE.get(p["module"], p["module"]), "actions": sorted({a for g in p["grants"].values() for a in _acts(g)})} for p in PSEUDO.values()]
        grid: dict[str, dict] = {}
        for role, res, action, scope in RolePermission.objects.values_list("role__key", "resource", "action", "scope"):
            grid.setdefault(res, {}).setdefault(role, {})[action] = scope
        return Response({"roles": [{"key": r.key, "name": r.name, "description": r.description, "system": r.is_system} for r in Role.objects.all()], "resources": rows, "grants": grid, "scopes": SCOPES, "actions": list(ACTIONS.values()), "editable": access.can("permissions", "update"), "sensitive": list(FIELD_CLASSES)})

    @docs("permissions_set", "Give or take away one permission", {"role": s.CharField(), "resource": s.CharField(), "action": s.CharField(), "scope": s.CharField(allow_blank=True)}, tag="Administration")
    def put(self, request):
        from .resources_core import NEVER_ADMIN, allowed_grant

        access = need(request.user, "permissions", "update")
        d = request.data
        role, res, action, scope = Role.objects.filter(key=d.get("role")).first(), d.get("resource"), d.get("action"), d.get("scope") or ""
        r = REGISTRY.get(res)
        if not role or (r is None and res not in PSEUDO):
            raise Problem("Choose a role and a kind of record.")
        if action not in ACTIONS.values() or scope not in ("", *dict(SCOPES)):
            raise Problem("Choose an action and a scope from the list.")
        if role.key == "candidate" and scope not in ("", "own"):
            raise Problem("A candidate can only ever see their own application.", code=403)
        if role.key == "candidate" and scope and not (r and r.candidate_path) and res not in ("guides", "checklist-items"):
            raise Problem("A candidate cannot be given access to this.", code=403)
        if scope and not allowed_grant(role.key, res):
            raise Problem("The system administrator role can never see pay, personal or case records.", code=403)
        if scope and not access.has_role("hr_head"):
            restricted = res in NEVER_ADMIN or (r is not None and (r.sensitive or getattr(r.model, "RESTRICTED", False)))
            if restricted:
                raise Problem("Only the HR head can give access to pay, personal or case records.", code=403)
            if role.key in access.roles and role.key != "employee":
                raise Problem("Another administrator must change the roles you hold yourself.", code=403)
        if res in ("permissions", "users", "roles", "user-roles") and scope and role.key not in ("sysadmin", "hr_head") and Role.objects.get(pk=role.pk).is_system:
            raise Problem("Only administrator roles can manage access.", code=403)
        old = RolePermission.objects.filter(role=role, resource=res, action=action).first()
        if not scope:
            if old:
                if role.key == "sysadmin" and res in ("permissions", "users") and action in ("view", "update"):
                    raise Problem("This would lock every administrator out.", code=409)
                old.delete()
        elif old:
            old.scope = scope
            old.save()
        else:
            RolePermission.objects.create(role=role, resource=res, action=action, scope=scope, created_by=request.user)
        return Response({"detail": "Saved. It takes effect at once."})


def _acts(grant):
    from .access import parse

    return [a for a, _ in parse(grant)]


def actions_of(r):
    yield "view"
    if r.creatable:
        yield "create"
    if r.editable:
        yield "update"
    if r.deletable:
        yield "delete"
    yield "export"
    if r.creatable:
        yield "import"
    used = {a.perm for a in r.actions} | {a for g in r.grants.values() for a in _acts(g)}
    yield from (a for a in ("process", "approve") if a in used)


# ---------------------------------------------------------------- editors


class Config(APIView):
    @docs("editor_config", "Names for the workflow, automation and connector editors", tag="Administration")
    def get(self, request):
        from .connectors import ADAPTERS

        a = Access.of(request.user)
        if not any(a.can(k) for k in ("workflows", "automation-rules", "connectors")):
            raise Problem("You do not have permission to see this.", code=403)
        return Response({
            "kinds": [{"key": k.key, "label": k.label, "resource": k.resource, "fields": condition_fields(REGISTRY[k.resource])} for k in workflow.KINDS.values()],
            "approvers": APPROVERS, "ops": [[k, v] for k, v in OPS.items()], "roles": [[r.key, r.name, r.pk] for r in Role.objects.all()],
            "triggers": [{"key": t.key, "label": t.label, "dated": bool(t.find)} for t in TRIGGERS.values()], "actions": [[k, v[0]] for k, v in AUTOMATED.items()],
            "recipients": [*[[k, v] for k, v in RECIPIENTS.items()], *[[f"role:{r.key}", f"Everyone with the role {r.name}"] for r in Role.objects.exclude(key="candidate")]],
            "adapters": [{"key": x.key, "label": x.label, "group": x.group, "help": x.help, "fields": [{"name": n, "label": label, "required": need_} for n, label, need_ in x.fields], "secret": x.secret_label} for x in ADAPTERS.values()] if a.can("connectors") else []})


def condition_fields(r):
    out = []
    for n in r.field_names:
        meta = r.field_meta(n)
        if meta["type"] not in ("json", "secret", "file", "longtext") and n not in ("id", "status", "created_at"):
            out.append({"name": n, "label": meta["label"], "type": meta["type"], "options": meta.get("options"), "target": meta.get("target")})
        if n == "employee":
            out += [{"name": f"employee.{x}", "label": f"Employee's {x.replace('_', ' ')}", "type": "link", "target": t} for x, t in (("company", "companies"), ("site", "sites"), ("department", "departments"), ("grade", "grades"), ("category", "employee-categories"))]
    return out


# ---------------------------------------------------------------- reports


class ReportCatalogue(APIView):
    @docs("report_catalogue", "What this person can build a report on", tag="Reports", responses=dict)
    def get(self, request):
        return Response(reports.catalogue(request.user))


DEFINITION = {"resource": s.CharField(), "columns": s.ListField(child=s.CharField(), required=False), "filters": s.ListField(child=s.DictField(), required=False), "group_by": s.ListField(child=s.CharField(), required=False), "aggregates": s.ListField(child=s.DictField(), required=False), "sort": s.CharField(required=False)}


def clean_definition(d):
    if not isinstance(d, dict):
        raise Problem("The report is not valid.")
    out = {"resource": str(d.get("resource", "")), "sort": str(d.get("sort") or "")}
    for k in ("columns", "group_by", "filters", "aggregates"):
        v = d.get(k) or []
        if not isinstance(v, list) or len(v) > 30 or any(not isinstance(x, str if k in ("columns", "group_by") else dict) for x in v):
            raise Problem(f"The {k.replace('_', ' ')} are not valid.", k)
        out[k] = v
    return out


class ReportPreview(APIView):
    @docs("report_preview", "Run a report and show the first rows, or download it", DEFINITION, tag="Reports")
    def post(self, request):
        d = clean_definition(request.data)
        fmt = request.GET.get("format_")
        heads, rows = reports.run(d, request.user, reports.LIMIT if fmt else 500)
        if fmt:
            if not Access.of(request.user).can(d["resource"], "export"):
                raise Problem("You do not have permission to export this.", code=403)
            title = str(request.data.get("name") or REGISTRY[d["resource"]].label_plural)[:100]
            audit.note("export", f"Report {title} as {fmt}", {"definition": [None, d]})
            return exports.export(fmt, title, heads, rows, "; ".join(reports.describe(d, request.user)))
        return Response({"columns": heads, "rows": rows, "filters": reports.describe(d, request.user), "more": len(rows) >= 500})


class ReportRun(APIView):
    @docs("report_run", "Run a saved report", tag="Reports")
    def get(self, request, pk):
        rep = Access.of(request.user).filter(REGISTRY["reports"]).filter(pk=pk).first()
        if not rep:
            raise Http404
        d = reports.definition(rep)
        fmt = request.GET.get("format_")
        heads, rows = reports.run(d, request.user, reports.LIMIT if fmt else 500)
        if fmt:
            if not Access.of(request.user).can(rep.resource, "export"):
                raise Problem("You do not have permission to export this.", code=403)
            audit.note("export", f"Report {rep.name} as {fmt}", model="core.ReportDefinition", object_id=rep.pk)
            return exports.export(fmt, rep.name, heads, rows, "; ".join(reports.describe(d, request.user)))
        return Response({"id": rep.pk, "name": rep.name, "definition": d, "columns": heads, "rows": rows, "filters": reports.describe(d, request.user), "more": len(rows) >= 500, "can_edit": rep.owner_id == request.user.pk})


# ---------------------------------------------------------------- imports


class ImportKinds(APIView):
    @docs("import_kinds", "What this person can import", tag="Import", responses=dict)
    def get(self, request):
        kinds = imports.available(request.user)
        if not kinds:
            raise Problem("You do not have permission to import anything.", code=403)
        return Response(kinds)


class ImportTemplate(APIView):
    @docs("import_template", "Download the Excel template", tag="Import", responses=bytes)
    def get(self, request, kind):
        return exports.download(imports.template(kind, request.user), exports.XLSX, f"{kind}-template.xlsx")


def job_out(job, user):
    from django.core.cache import cache

    imp = imports.importer(job.kind, user)
    d = {"id": job.pk, "kind": job.kind, "filename": job.filename, "status": job.status, "headers": job.headers, "mapping": job.mapping, "options": job.options, "rows": len(job.rows), "sample": [r[:-1] for r in job.rows[:5]], "columns": [c.meta() for c in imp.columns()], "errors": job.errors[:500], "error_count": len(job.errors), "result": job.result, "at": job.created_at}
    if job.result.get("running"):
        d["done"] = cache.get(f"import:{job.pk}", 0)
    return d


def my_job(user, pk):
    job = ImportJob.objects.filter(pk=pk, created_by=user).first()
    if not job:
        raise Http404
    return job


class Imports(APIView):
    @docs("import_list", "This person's recent imports", tag="Import", responses=dict)
    def get(self, request):
        return Response([{"id": j.pk, "kind": j.kind, "filename": j.filename, "status": j.status, "at": j.created_at, "result": j.result} for j in ImportJob.objects.filter(created_by=request.user)[:30]])

    @docs("import_upload", "Upload a file and match its columns", tag="Import", request={"multipart/form-data": {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}, "kind": {"type": "string"}}}})
    def post(self, request):
        kind, f = str(request.data.get("kind", "")), request.FILES.get("file")
        imp = imports.importer(kind, request.user)
        if not f:
            raise Problem("Choose a file first.", "file")
        if f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
            raise Problem(f"The file is larger than {settings.MAX_UPLOAD_MB} MB.", "file")
        heads, rows = imports.read(f)
        job = ImportJob.objects.create(kind=kind, filename=f.name[:200], headers=heads, rows=rows, mapping=imports.suggest(imp, heads), created_by=request.user)
        return Response(job_out(job, request.user), status=201)


class ImportOne(APIView):
    @docs("import_read", "One import, with its errors", tag="Import")
    def get(self, request, pk):
        return Response(job_out(my_job(request.user, pk), request.user))

    @docs("import_run", "Check the file, or save it", {"mapping": s.DictField(), "options": s.DictField(required=False), "commit": s.BooleanField(required=False)}, tag="Import")
    def post(self, request, pk):
        from .db import on_commit
        from .tasks import run_import

        job = my_job(request.user, pk)
        if job.status == "committed" or job.result.get("running"):
            raise Problem("This import is already running or finished. Upload the file again to repeat it.", code=409)
        mapping, options = request.data.get("mapping", job.mapping), request.data.get("options", job.options)
        if not isinstance(mapping, dict) or not isinstance(options, dict):
            raise Problem("Match the columns first.", "mapping")
        commit = bool(request.data.get("commit"))
        if commit and job.status != "checked":
            raise Problem("Check the file first, so that you can see any errors.", code=409)
        job.mapping, job.options = {str(k): str(v) for k, v in mapping.items() if v}, {k: options[k] for k in ("date_order", "skip_errors", "fixed") if k in options}
        job.result = {"running": True}
        job.save()
        on_commit(lambda: run_import.delay(job.pk, request.user.pk, commit, in_practice()))
        job.refresh_from_db()
        return Response(job_out(job, request.user))


class ImportErrors(APIView):
    @docs("import_errors", "Download the rows that failed", tag="Import", responses=bytes)
    def get(self, request, pk):
        job = my_job(request.user, pk)
        return exports.export("xlsx", "Import errors", ["Row", "Column", "Value", "What to fix"], [[e["row"], e["column"], e["value"], e["error"]] for e in job.errors])


# ---------------------------------------------------------------- letters, help, setup, personal data


class LetterImport(APIView):
    """An existing letter becomes a template. HR checks the copy and the marked words before anything is saved."""

    def allow(self, request):
        if not Access.of(request.user).can("letter-templates", "create"):
            raise Problem("You do not have permission to add letter templates.", code=403)

    def file(self, request):
        from .models import Document

        d = Document.objects.filter(pk=request.data.get("file") if str(request.data.get("file")).isdigit() else 0, created_by=request.user, owner_resource="").first()
        if not d:
            raise Problem("Upload the letter first.", "file")
        return d

    @docs("letter_places", "Details of a person that a letter can contain", tag="Documents")
    def get(self, request):
        from . import letter_import as li
        from .models import LetterTemplate

        self.allow(request)
        return Response({"kinds": list({t.key: [t.key, t.name] for t in LetterTemplate.objects.filter(active=True).order_by("-company_id", "name")}.values()), "places": li.PLACES})

    @docs("letter_import", "Read an existing letter from a scan, photo, PDF or Word file", {"file": s.IntegerField()}, tag="Documents")
    def post(self, request):
        from . import letter_import as li

        self.allow(request)
        html, note = li.read(self.file(request), request.user)
        return Response({"html": html, "found": li.find(html), "note": note, "places": li.PLACES})

    @docs("letter_import_save", "Save the copy as a template", {"file": s.IntegerField(), "html": s.CharField(), "swaps": s.ListField(), "key": s.CharField(required=False), "name": s.CharField(required=False), "subject": s.CharField(required=False), "company": s.IntegerField(required=False), "look": s.DictField(required=False), "signature": s.BooleanField(required=False)}, tag="Documents")
    def put(self, request):
        from org.models import Company

        from . import letter_import as li

        self.allow(request)
        d = request.data
        company = Company.objects.filter(pk=d["company"]).first() if str(d.get("company") or "").isdigit() else None
        t = li.save(request.user, self.file(request) if d.get("file") else None, key=str(d.get("key") or ""), name=str(d.get("name") or ""), subject=str(d.get("subject") or ""), html=str(d.get("html") or "")[:200_000], swaps=d.get("swaps") if isinstance(d.get("swaps"), list) else [], company=company, look=d.get("look"), signature=d.get("signature") is not False)
        return Response({"detail": "The template is ready and in use." + (" The uploaded letter was deleted." if d.get("file") else ""), "id": t.pk})


class TemplateEdit(APIView):
    def one(self, request, pk, perm="view"):
        t = Access.of(request.user).filter(REGISTRY["letter-templates"], perm).filter(pk=pk).first()
        if not t:
            raise Http404
        return t

    @docs("letter_template_preview", "A template as a PDF, with an example person or with its placeholders", tag="Documents", responses=bytes)
    def get(self, request, pk):
        from .letters import sample_pdf

        t = self.one(request, pk)
        r = exports.download(sample_pdf(t, blank="blank" in request.GET), "application/pdf", f"{t.key}.pdf")
        if "download" not in request.GET:
            r["Content-Disposition"] = f'inline; filename="{t.key}.pdf"'
            r["X-Frame-Options"] = "SAMEORIGIN"
            r["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'self'"
        return r

    @docs("letter_template_edit", "Change the words of a template. If letters were already issued from it, a new version is made and used", {"subject": s.CharField(), "body": s.CharField()}, tag="Documents")
    def post(self, request, pk):
        from .letters import reword

        t = reword(self.one(request, pk, "update"), str(request.data.get("subject") or ""), str(request.data.get("body") or ""), request.user)
        return Response({"detail": f"Saved as version {t.version}." if t.pk != int(pk) else "Saved.", "id": t.pk})


class FormsOwed(APIView):
    @docs("forms_owed", "Joining forms the signed-in person still has to send, and answers that are already known", tag="Me")
    def get(self, request):
        from . import forms

        e = request.user.employee
        return Response({"owed": [{"id": f.pk, "name": f.name, "description": f.description, "basis": f.basis} for f in forms.owed(e)], "known": {k: v for k, v in forms.known(e).items() if k in FILLS} if e else {}})


class FormPdf(APIView):
    @docs("form_pdf", "A form that was sent, as a PDF", tag="Documents", responses=bytes)
    def get(self, request, pk):
        from . import forms

        x = Access.of(request.user).filter(REGISTRY["form-submissions"]).filter(pk=pk).select_related("form", "employee__company").first()
        if not x:
            raise Http404
        return exports.download(forms.pdf(x), "application/pdf", f"form-{x.pk}.pdf")


class LetterPdf(APIView):
    @docs("letter_pdf", "A letter as a PDF", tag="Documents", responses=bytes)
    def get(self, request, pk):
        from .letters import digest, pdf

        n = Access.of(request.user).filter(REGISTRY["letters"]).filter(pk=pk).first()
        if not n:
            raise Http404
        if n.signature_hash and digest(n) != n.signature_hash:
            raise Problem("The text of this letter has changed since it was signed. Tell HR.", code=409)
        r = exports.download(pdf(n), "application/pdf", f"{n.number}.pdf")
        if "download" not in request.GET:
            r["Content-Disposition"] = f'inline; filename="{n.number}.pdf"'
            r["X-Frame-Options"] = "SAMEORIGIN"
            r["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'self'"
        return r


class GuideView(APIView):
    @docs("guide", "The help panel for a screen", tag="Help")
    def get(self, request):
        access = Access.of(request.user)
        need(request.user, "guides")
        screen = request.GET.get("screen", "")[:100]
        role = request.GET.get("role") if request.GET.get("role") in access.roles else None
        qs = Guide.objects.filter(published=True, screen=screen)
        g = (qs.filter(role__key=role).first() if role else None) or qs.filter(role__isnull=True).first()
        if g:
            return Response({"title": g.title, "purpose": g.purpose, "steps": g.steps, "mistakes": g.mistakes, "highlights": g.highlights, "id": g.pk if access.can("guides", "update") else None})
        key = screen.removeprefix("r/")
        r = REGISTRY.get(key)
        if r and (access.can(r) or access.can(r, "create")):  # every list screen has help, even before anyone writes a guide for it
            steps = ["Search or filter the list to find a record.", "Open a row to see its details, history and approvals."]
            if access.can(r, "create") and r.creatable:
                steps.append(f"Press “Add {low(r.label)}”." + (" It goes to the approver by itself." if r.workflow else ""))
            if access.can(r, "export"):
                steps.append("Press “Export” for Excel, CSV or PDF. The file has only what you may see.")
            steps += [f"“{a.label}”: {a.help}" for a in r.actions if a.help and access.can(r, a.perm)]
            return Response({"title": r.label_plural, "purpose": r.help or f"See and manage {low(r.label_plural)}.", "steps": steps, "mistakes": ["A sent request cannot be edited. Withdraw it, then change it."] if r.workflow else [], "highlights": [{"control": "new", "text": f"Add a {low(r.label)} here."}, {"control": "search", "text": "Type any part of a name or code."}, {"control": "export", "text": "Download the list."}], "id": None})
        return Response({"title": "Help", "purpose": "Search the help articles, or ask HR.", "steps": [], "mistakes": [], "highlights": [], "id": None})


class HelpSearch(APIView):
    @docs("help_search", "Search help articles, guides and policies", tag="Help", responses=dict)
    def get(self, request):
        from ai.rag import cite, search

        q = request.GET.get("q", "").strip()[:200]
        if len(q) < 2:
            return Response([])
        return Response([{**cite(c), "text": c.text[:300]} for c in search(request.user, q, 8)])


class Setup(APIView):
    @docs("setup_tasks", "First steps for this person's role", tag="Help", responses=dict)
    def get(self, request):
        access = Access.of(request.user)
        role = request.GET.get("role") if request.GET.get("role") in access.roles else next((r for r in menus.ORDER if r in access.roles), "employee")
        done = set(SetupTask.objects.filter(user=request.user).values_list("key", flat=True))
        return Response([{"key": f"{role}.{k}", "label": label, "url": url, "done": f"{role}.{k}" in done} for k, label, url, need_ in menus.SETUP.get(role, []) if menus.allowed(access, need_)])

    @docs("setup_task_done", "Tick or untick a first step", {"key": s.CharField(), "done": s.BooleanField()}, tag="Help")
    def post(self, request):
        key = str(request.data.get("key", ""))
        role, _, k = key.partition(".")
        if k not in [x[0] for x in menus.SETUP.get(role, [])]:
            raise Problem("There is no such step.")
        if request.data.get("done", True):
            SetupTask.objects.get_or_create(user=request.user, key=key)
        else:
            SetupTask.objects.filter(user=request.user, key=key).delete()
        return Response({"detail": "Saved."})


class MyData(APIView):
    @docs("my_data", "Download a copy of everything held about you", tag="Me", responses=bytes)
    def get(self, request):
        from .privacy import person_export

        e = request.user.employee
        if not e:
            raise Problem("There is no employee record for this account.", code=404)
        audit.note("personal data copy", str(e), model="people.Employee", object_id=e.pk)
        return exports.download(person_export(e), "application/zip", f"my-data-{datetime.date.today():%Y%m%d}.zip")


class DataCopy(APIView):
    @docs("data_copy", "A copy of one person's data, to answer a data protection request", tag="Administration", responses=bytes)
    def get(self, request, pk):
        from .privacy import person_export

        access = need(request.user, "data-requests", "process")
        req = access.filter(REGISTRY["data-requests"], "process").filter(pk=pk, kind="export").first()
        if not req:
            raise Http404
        audit.note("personal data copy", str(req.employee), model="people.Employee", object_id=req.employee_id)
        return exports.download(person_export(req.employee), "application/zip", f"data-{req.employee.code}.zip")


class Health(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    @docs("health", "Whether the service and what it depends on are working", tag="System")
    def get(self, request):
        from django.core.cache import cache
        from django.db import connections

        out = {}
        for name, test in (("database", lambda: connections["default"].cursor().execute("SELECT 1")), ("cache", lambda: cache.set("health", 1, 10))):
            try:
                test()
                out[name] = "ok"
            except Exception:
                out[name] = "down"
        return Response(out, status=200 if set(out.values()) == {"ok"} else 503)

