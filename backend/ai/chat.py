"""The assistant. It can only use the tools below, each of which checks the user's permission. It prepares requests; people send them."""
import json

from django.utils import timezone

from core import reports, services
from core.access import Access
from core.errors import Problem
from core.resources import REGISTRY

from . import rag, service
from .models import Conversation, Message

LANGUAGES = {"en": "English", "ta": "Tamil", "hi": "Hindi"}
HIDDEN = {"cases", "case-entries", "case-notices", "audit", "users", "user-roles", "ai-keys", "connectors", "connector-logs", "settings", "face-templates", "bank-accounts", "kiosk-reviews", "kiosk-devices", "feedback"}
DRAFTS = {"leave-requests": "Leave request", "claims": "Claim", "tickets": "Question or problem for HR", "regularisations": "Attendance correction", "outdoor-requests": "On duty, work from home or gate pass", "travel-requests": "Travel request"}


def obj(props, required=()):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


TEXT = {"type": "string"}
TOOLS = [
    {"name": "search_documents", "description": "Search the policies, circulars and help articles this person may read. Use it for any question about rules, benefits or how something works. Cite the results by their number.", "schema": obj({"query": TEXT}, ["query"])},
    {"name": "my_facts", "description": "This person's own leave balances, attendance this month, next holidays, latest payslip total and open requests.", "schema": obj({})},
    {"name": "find_records", "description": "List records this person may see. Use `kinds` first if you do not know the name of the kind of record.", "schema": obj({"resource": TEXT, "search": TEXT, "filters": {"type": "array", "items": obj({"field": TEXT, "value": TEXT}, ["field", "value"])}}, ["resource"])},
    {"name": "kinds", "description": "The kinds of record this person may see, with their fields.", "schema": obj({})},
    {"name": "run_report", "description": "Counts and totals over records this person may see. Filters use the fields from `kinds`.", "schema": obj({"resource": TEXT, "group_by": {"type": "array", "items": TEXT}, "aggregates": {"type": "array", "items": obj({"fn": {"type": "string", "enum": ["count", "sum", "avg", "min", "max"]}, "field": TEXT}, ["fn"])},
                                                                                                                                                 "filters": {"type": "array", "items": obj({"field": TEXT, "op": {"type": "string", "enum": list(reports.OPS)}, "value": TEXT}, ["field", "op"])}}, ["resource"])},
    {"name": "prepare_request", "description": "Prepare a request for this person to check and send. It is not sent until they press the button. Use kind `tickets` to hand a question over to HR.",
     "schema": obj({"kind": {"type": "string", "enum": list(DRAFTS)}, "values": {"type": "array", "items": obj({"field": TEXT, "value": TEXT}, ["field", "value"])}}, ["kind", "values"])},
]


def visible(access):
    return [r for r in REGISTRY.values() if access.can(r) and r.key not in HIDDEN and not getattr(r.model, "RESTRICTED", False)]


def my_facts(user, access):
    from payroll.models import Payslip
    from workforce import leave
    from workforce.models import AttendanceDay

    e = user.employee
    if not e:
        raise Problem("This account has no employee record.")
    today = timezone.localdate()
    days = AttendanceDay.objects.filter(employee=e, date__gte=today.replace(day=1)).values_list("date", "status", "exception")
    slip = Payslip.objects.filter(pk__in=access.filter(REGISTRY["payslips"]).filter(employee=e).values("pk")).order_by("-end").first()
    open_ = access.filter(REGISTRY["requests"]).filter(status="pending")
    return {"today": today, "leave_balances": leave.balances(e), "attendance_this_month": [[d.isoformat(), s, x] for d, s, x in days], "latest_payslip": {"period_end": slip.end, "gross": slip.gross, "net": slip.net} if slip else None, "waiting_requests": [str(i.title) for i in open_[:10]]}


def find_records(user, access, a):
    r = REGISTRY.get(a.get("resource", ""))
    if not r or r not in visible(access):
        raise Problem("There is no such kind of record, or you do not have permission to see it. Use the kinds tool for the list.")
    qs = access.filter(r)
    if a.get("filters"):
        qs = services.apply_filters(r, qs, {f["field"]: f["value"] for f in a["filters"]}, access)
    if a.get("search") and r.search:
        qs = qs.filter(services.search_q(r, a["search"]))
    rows = []
    for o in services.sort(r, qs, None, access)[:20]:
        d = r.out(o, access, list(r.list_fields))
        rows.append({"label": d["_label"], **{n: d.get(f"{n}__label", d.get(n)) for n in r.list_fields if n in d}, "link": f"/r/{r.key}/{o.pk}"})
    return {"total": qs.count(), "shown": rows}


def prepare(user, access, a):
    r = REGISTRY.get(a.get("kind", ""))
    if a.get("kind") not in DRAFTS or not access.can(r, "create"):
        raise Problem("You cannot create this kind of request.")
    values, labels = {}, {}
    for item in a.get("values", []):
        n, v = item["field"], item["value"]
        if n not in r.fields or n in r.readonly or n in r.sensitive or n == r.emp_path or not r.fields[n].editable:
            raise Problem(f"There is no field “{n}”. The fields are: {', '.join(x['name'] for x in form(r))}.")
        meta = r.field_meta(n)
        if meta["type"] == "link":
            from core.imports import Finder, RowError

            try:
                values[n] = Finder(access).find(r.fields[n].related_model, v, n)
            except RowError as e:
                raise Problem(e.message)
            labels[n] = str(r.fields[n].related_model.objects.get(pk=values[n]))
        elif meta["type"] == "choice" and v not in [o[0] for o in meta["options"]]:
            raise Problem(f"{meta['label']} must be one of: {', '.join(o[0] for o in meta['options'])}.")
        else:
            values[n] = v
    missing = [f["name"] for f in form(r) if f["required"] and f["name"] not in values]
    if missing:
        raise Problem(f"Ask the person for: {', '.join(missing)}.")
    return {"resource": r.key, "title": DRAFTS[r.key], "values": values, "labels": labels}


def form(r):
    return [m for m in (r.field_meta(n) for n in r.field_names) if not m["readonly"] and m["name"] != r.emp_path and m["type"] != "file" and not m.get("staff")]


def use(user, name, a, state):
    """Runs one tool and returns text for the model. `state` collects citations and drafts for the screen."""
    access = Access.of(user)
    if not isinstance(a, dict):
        raise Problem("The tool input was not valid.")
    if name == "search_documents":
        found = rag.search(user, str(a.get("query", "")))
        out = []
        for c in found:
            ref = rag.cite(c)
            if ref not in state["cites"]:
                state["cites"].append(ref)
            out.append(f"[{state['cites'].index(ref) + 1}] {c.title} – {c.section}\n{service.document(c.text, 'policy')}")
        return "\n\n".join(out) or "Nothing was found in the documents this person may read. Say so, and offer to ask HR."
    if name == "my_facts":
        result = my_facts(user, access)
    elif name == "kinds":
        result = [{"resource": r.key, "label": r.label_plural, "fields": [n for n in r.list_fields]} for r in visible(access)]
    elif name == "find_records":
        result = find_records(user, access, a)
    elif name == "run_report":
        d = {k: a[k] for k in ("resource", "group_by", "aggregates", "filters") if a.get(k)}
        if d.get("resource") in HIDDEN:
            raise Problem("That kind of record cannot be used here.")
        d.setdefault("group_by", ["status"] if "status" in getattr(REGISTRY.get(d.get("resource")), "fields", {}) else [])
        heads, rows = reports.run(d, user, 60)
        state["filters"] = reports.describe(d, user)
        result = {"filters_used": state["filters"], "columns": heads, "rows": rows}
    elif name == "prepare_request":
        draft = prepare(user, access, a)
        state["drafts"].append(draft)
        return "Ready. Tell the person to check it below and press Send. It has not been sent."
    else:
        raise Problem("There is no such tool.")
    return service.document(json.dumps(result, default=str, ensure_ascii=False)[:12000], "records")


def system(user, screen):
    today = timezone.localdate()
    lang = LANGUAGES.get(user.language, "English")
    return (f"You are the HR assistant inside the company's HR system. Today is {today:%A %d %B %Y}. The person prefers {lang}; answer in the language they write in. They are looking at the screen “{screen[:80]}”.\n"
            "Answer briefly in plain words. For anything about rules or policy, search the documents first and cite them like [1]. If the documents do not answer it, say so plainly and offer to prepare a ticket for HR. "
            "Never guess a policy, a balance or an amount. If a tool says there is no permission, tell the person that, and do not try another way round. You cannot change records. You can prepare a request, which the person checks and sends.")


def answer(user, conversation, text, screen=""):
    Message.objects.create(conversation=conversation, role="user", text=text)
    if not conversation.title:
        conversation.title = text[:80]
        conversation.save()
    state = {"cites": [], "drafts": [], "filters": []}
    if not service.ready(user, "chat"):
        found = rag.search(user, text, 4)
        state["cites"] = [rag.cite(c) for c in found]
        body = ("These sections may answer your question:\n\n" + "\n\n".join(f"[{i}] {c.title}, {c.section}: {c.text[:300]}" for i, c in enumerate(found, 1))) if found else "Nothing was found in the documents you can read. You can ask HR by raising a ticket."
        return Message.objects.create(conversation=conversation, role="assistant", text=body, data={**state, "ai": False, "note": service.NO_KEY})
    past = list(conversation.messages.order_by("-id")[1:13])[::-1]
    while past and past[0].role != "user":
        past.pop(0)
    messages = [{"role": m.role, "text": m.text} for m in past] + [{"role": "user", "text": text}]
    sys = system(user, screen)
    reply = None
    for _ in range(6):
        reply = service.ask(user, "chat", sys, messages, tools=TOOLS)
        if not reply.calls:
            break
        messages.append({"role": "assistant", "raw": reply.raw, "text": reply.text})
        results = []
        for c in reply.calls:
            try:
                results.append({"id": c["id"], "name": c["name"], "content": use(user, c["name"], c["input"], state)})
            except Problem as e:
                results.append({"id": c["id"], "name": c["name"], "content": e.message, "error": True})
        messages.append({"role": "tools", "results": results})
    body = reply.text if reply and reply.text and not reply.calls else "I could not finish this. Try a simpler question, or raise a ticket for HR."
    return Message.objects.create(conversation=conversation, role="assistant", text=body, data={**state, "ai": True})


def start(user):
    return Conversation.objects.create(user=user, created_by=user)
