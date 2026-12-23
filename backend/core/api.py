"""One set of endpoints for each registered resource."""
from django.http import FileResponse, Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from . import audit, services, workflow
from .access import Access
from .models import AuditLog, Document
from .resources import MODULES, REGISTRY, low
from .serializers import serializer_for

RESERVED = {"page", "page_size", "q", "sort", "fields", "format_"}
LABELS = dict(MODULES)


class ActionInput(serializers.Serializer):
    """Fields depend on the action; see `actions` in the resource metadata."""


def page_params(request):
    try:
        page = max(int(request.GET.get("page", 1)), 1)
        size = min(max(int(request.GET.get("page_size", 25)), 1), 200)
    except ValueError:
        page, size = 1, 25
    return page, size


def listing(r, request):
    access = Access.of(request.user)
    qs = access.filter(r)
    qs = services.apply_filters(r, qs, {k: v for k, v in request.GET.items() if k not in RESERVED and v != ""}, access)
    if request.GET.get("q") and r.search:
        qs = qs.filter(services.search_q(r, request.GET["q"]))
    return services.sort(r, qs, request.GET.get("sort"), access), access


class ResourceView(APIView):
    resource = ""

    @property
    def r(self):
        return REGISTRY[self.resource]


class ListView(ResourceView):
    def get(self, request):
        r = self.r
        if not Access.of(request.user).can(r):
            raise services.Problem("You do not have permission to see this.", code=403)
        qs, access = listing(r, request)
        page, size = page_params(request)
        return Response({"count": qs.order_by().count(), "page": page, "page_size": size,
                         "results": [r.out(o, access, [*dict.fromkeys([*r.list_fields, *(["status"] if "status" in r.fields else [])])]) for o in qs[(page - 1) * size:page * size]]})

    def post(self, request):
        submit = str(request.data.get("_draft", "")).lower() not in ("1", "true")
        obj = services.save(self.r, request.user, {k: v for k, v in request.data.items() if not k.startswith("_")}, submit=submit)
        return Response(detail(self.r, obj, request.user), status=201)


def detail(r, obj, user):
    access = Access.of(user)
    d = r.out(obj, access)
    d["_actions"] = [a.meta() for a in r.available_actions(obj, access)]
    locked = bool(r.workflow and r.immutable_after_submit and obj.status not in ("draft", "returned"))
    d["_can"] = {"update": r.editable and not locked and access.can(r, "update") and access.filter(r, "update").filter(pk=obj.pk).exists(),
                 "delete": r.deletable and access.can(r, "delete") and access.filter(r, "delete").filter(pk=obj.pk).exists()}
    if r.workflow:
        d["_workflow"] = workflow.timeline(r.key, obj.pk)
    return d


class DetailView(ResourceView):
    def get(self, request, pk):
        return Response(detail(self.r, services.get(self.r, pk, request.user), request.user))

    def patch(self, request, pk):
        obj = services.get(self.r, pk, request.user, "update")
        obj = services.save(self.r, request.user, {k: v for k, v in request.data.items() if not k.startswith("_")}, obj)
        return Response(detail(self.r, obj, request.user))

    def delete(self, request, pk):
        services.delete(self.r, request.user, services.get(self.r, pk, request.user, "delete"))
        return Response(status=204)


class ActionView(ResourceView):
    def post(self, request, pk, name):
        a = next((x for x in self.r.all_actions if x.name == name and not x.collection), None)
        if a is None:
            raise Http404
        obj = services.get(self.r, pk, request.user, a.perm)
        result = services.run_action(self.r, name, request.user, obj, request.data)
        fresh = Access.of(request.user).filter(self.r).filter(pk=pk).first()
        return Response({**result, "record": detail(self.r, fresh, request.user) if fresh else None})


class CollectionActionView(ResourceView):
    def post(self, request, name):
        return Response(services.run_action(self.r, name, request.user, None, request.data))


class MetaView(ResourceView):
    def get(self, request):
        access = Access.of(request.user)
        if not any(access.can(self.r, a) for a in ("view", "create", "process")):
            raise services.Problem("You do not have permission to see this.", code=403)
        return Response(self.r.meta(access))


class OptionsView(ResourceView):
    """Names for a picker. Shared lists show names only; everything else follows the view permission."""

    def get(self, request):
        r, access = self.r, Access.of(request.user)
        staff = bool([x for x in access.roles if x != "candidate"])
        if not (r.lookup and staff) and not access.can(r):
            raise services.Problem("You do not have permission to see this.", code=403)
        everyone = r.key == "employees" and staff and access.user.employee_id and request.GET.get("colleagues") == "1"
        qs = r.queryset() if r.lookup or everyone else access.filter(r)
        if r.key == "employees":
            qs = qs.exclude(status="separated")
        if r.key == "users":
            qs = qs.filter(is_active=True, candidate__isnull=True)
        if "active" in r.fields:
            qs = qs.filter(active=True)
        if request.GET.get("id"):
            qs = r.queryset().filter(pk__in=[i for i in request.GET["id"].split(",") if i.isdigit()]) if r.lookup else qs.filter(pk__in=[i for i in request.GET["id"].split(",") if i.isdigit()])
        elif request.GET.get("q") and r.search:
            qs = qs.filter(services.search_q(r, request.GET["q"]))
        return Response([{"id": o.pk, "label": str(o)} for o in qs[:30]])


class HistoryView(ResourceView):
    def get(self, request, pk):
        r = self.r
        obj = services.get(r, pk, request.user)
        access = Access.of(request.user)
        if not access.beyond_own(r, "view") and not r.workflow:
            raise services.Problem("You do not have permission to see the change history.", code=403)
        hidden = r.hidden_fields(access, obj)
        rows = AuditLog.objects.filter(model=r.model._meta.label, object_id=str(pk)).select_related("user")[:100]
        return Response([{"at": x.at, "by": str(x.user) if x.user_id else "System", "action": x.action, "source": x.source,
                          "changes": [{"field": k, "old": v[0], "new": v[1]} for k, v in x.changes.items() if k not in hidden]} for x in rows])


class ExportView(ResourceView):
    def get(self, request):
        from .exports import export

        r = self.r
        access = Access.of(request.user)
        if not access.can(r, "export"):
            raise services.Problem("You do not have permission to export this.", code=403)
        qs, _ = listing(r, request)
        qs = access.filter(r, "export", qs)
        blocked = {n for n, c in r.sensitive.items() if not access.sees(c)}
        names = [n for n in (request.GET.get("fields", "").split(",") if request.GET.get("fields") else [*r.list_fields]) if (n in r.fields or n in r.computed) and n not in blocked]
        fmt = request.GET.get("format_", "xlsx")
        audit.note("export", f"{r.label_plural} as {fmt}", {"columns": [None, names]}, model=r.model._meta.label, restricted=getattr(r.model, "RESTRICTED", False))
        rows = ([_text(d, n) for n in names] for d in (r.out(o, access, names) for o in qs[:50000]))
        return export(fmt, r.label_plural, [r.field_meta(n)["label"] for n in names], rows)


def _text(d, n):
    v = d.get(f"{n}__label", d.get(n))
    return ", ".join(map(str, v)) if isinstance(v, list) else v


class FileView(APIView):
    @extend_schema(responses={200: bytes}, tags=["Files"], operation_id="file_open")
    def get(self, request, pk):
        doc = Document.objects.filter(pk=pk).first()
        if not doc or not services.can_open(doc, request.user):
            raise Http404
        inline = doc.content_type in ("application/pdf", "image/png", "image/jpeg", "image/webp") and "download" not in request.GET
        r = FileResponse(doc.file.open("rb"), content_type=doc.content_type, as_attachment=not inline, filename=doc.name)
        r["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; object-src 'self'; plugin-types application/pdf"
        r["X-Frame-Options"] = "SAMEORIGIN"
        return r


class UploadView(APIView):
    @extend_schema(tags=["Files"], operation_id="file_upload", request={"multipart/form-data": {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}}}},
                   responses={201: {"type": "object", "properties": {"id": {"type": "integer"}, "name": {"type": "string"}}}})
    def post(self, request):
        f = request.FILES.get("file")
        if not f:
            raise services.Problem("Choose a file first.", "file")
        doc = services.store_file(f, request.user)
        return Response({"id": doc.pk, "name": doc.name, "size": doc.size, "content_type": doc.content_type}, status=201)


LIST_PARAMS = [OpenApiParameter("page", int), OpenApiParameter("page_size", int), OpenApiParameter("q", str, description="Search text"),
               OpenApiParameter("sort", str, description="Field name; put - in front for descending")]


def urls():
    """URL patterns for every resource, each with its own schema so the API reference is complete."""
    from django.urls import path

    out = []
    for key, r in REGISTRY.items():
        data = serializer_for(key)
        tag = [LABELS.get(r.module, r.module)]
        page = type(f"{data.__name__}Page", (serializers.Serializer,), {"count": serializers.IntegerField(), "page": serializers.IntegerField(), "page_size": serializers.IntegerField(), "results": data(many=True)})
        op = key.replace("-", "_").replace(".", "_")
        filters = [OpenApiParameter(f, str) for f in r.filters]

        def make(base, **docs):
            cls = type(f"{op}_{base.__name__}", (base,), {"resource": key})
            for method, doc in docs.items():
                original = getattr(base, method)

                def handler(self, request, *a, __f=original, **k):
                    return __f(self, request, *a, **k)

                handler.__name__ = method
                setattr(cls, method, extend_schema(tags=tag, **doc)(handler))
            return cls.as_view()

        acts = "; ".join(f"`{a.name}`: {a.label}" for a in r.all_actions)
        out += [
            path(f"r/{key}/", make(ListView, get=dict(operation_id=f"{op}_list", summary=f"List {low(r.label_plural)}", description=r.help, parameters=LIST_PARAMS + filters, responses=page),
                                   post=dict(operation_id=f"{op}_create", summary=f"Create {low(r.label)}", request=data, responses={201: data}))),
            path(f"r/{key}/meta/", make(MetaView, get=dict(operation_id=f"{op}_meta", summary="Fields, permissions and actions", responses=dict))),
            path(f"r/{key}/options/", make(OptionsView, get=dict(operation_id=f"{op}_options", summary="Names for a picker", responses=dict))),
            path(f"r/{key}/export/", make(ExportView, get=dict(operation_id=f"{op}_export", summary="Export to Excel, CSV or PDF", parameters=[*LIST_PARAMS[2:], OpenApiParameter("format_", str, enum=["xlsx", "csv", "pdf"])], responses=bytes))),
            path(f"r/{key}/do/<slug:name>/", make(CollectionActionView, post=dict(operation_id=f"{op}_do", summary="Run a list action", description=acts, request=ActionInput, responses=dict))),
            path(f"r/{key}/<int:pk>/", make(DetailView, get=dict(operation_id=f"{op}_read", summary=f"Read {low(r.label)}", responses=data),
                                            patch=dict(operation_id=f"{op}_update", summary=f"Change {low(r.label)}", request=data, responses=data),
                                            delete=dict(operation_id=f"{op}_delete", summary=f"Delete {low(r.label)}", responses={204: None}))),
            path(f"r/{key}/<int:pk>/history/", make(HistoryView, get=dict(operation_id=f"{op}_history", summary="Change history", responses=dict))),
            path(f"r/{key}/<int:pk>/do/<slug:name>/", make(ActionView, post=dict(operation_id=f"{op}_action", summary="Run an action", description=acts, request=ActionInput, responses=dict))),
        ]
    return out
