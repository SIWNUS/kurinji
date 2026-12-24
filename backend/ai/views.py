from django.db.models import Count, Sum
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.views import APIView

from core import audit, services
from core.access import Access
from core.errors import Problem
from core.models import Document, Setting
from core.resources import REGISTRY
from core.views_auth import docs, limit

from . import chat, features, ocr, service
from .models import FEATURES, PROVIDERS, AiFeature, AiKey, AiUsage, Conversation, OcrJob


def admin(user):
    if not Access.of(user).can("ai-keys", "update"):
        raise Problem("Only a system administrator can change AI settings.", code=403)


def key_out(k):
    return {"id": k.pk, "name": k.name, "provider": k.provider, "provider_label": k.get_provider_display(), "base_url": k.base_url, "active": k.active, "last_tested": k.last_tested, "last_result": k.last_result}


class Settings(APIView):
    @docs("ai_settings", "AI keys, features, limits and use this month", tag="AI")
    def get(self, request):
        a = Access.of(request.user)
        if not a.can("ai-features"):
            raise Problem("You do not have permission to see AI settings.", code=403)
        start = timezone.localdate().replace(day=1)
        use = {r["feature"]: r for r in AiUsage.objects.filter(at__date__gte=start).values("feature").annotate(calls=Count("id"), tokens_in=Sum("tokens_in"), tokens_out=Sum("tokens_out"))}
        have = {f.feature: f for f in AiFeature.objects.select_related("key")}
        edit = a.can("ai-keys", "update")
        return Response({"editable": edit, "keys": [key_out(k) for k in AiKey.objects.filter(user__isnull=True)] if edit else [], "providers": PROVIDERS, "setting": {"personal_keys": service.allow_personal(), "image_ocr": bool(ocr.setting().get("image_ocr"))},
                         "features": [{"feature": k, "label": v, "key": have[k].key_id if k in have else None, "model": have[k].model if k in have else "", "enabled": have[k].enabled if k in have else True, "monthly_calls": have[k].monthly_calls if k in have else 5000, "monthly_tokens": have[k].monthly_tokens if k in have else 5_000_000,
                                       "ready": service.ready(None, k), "use": {x: use.get(k, {}).get(x) or 0 for x in ("calls", "tokens_in", "tokens_out")}} for k, v in FEATURES]})

    @docs("ai_settings_save", "Change a feature, or what is allowed", {"feature": s.CharField(required=False), "key": s.IntegerField(required=False, allow_null=True), "model": s.CharField(required=False), "enabled": s.BooleanField(required=False), "monthly_calls": s.IntegerField(required=False), "monthly_tokens": s.IntegerField(required=False), "personal_keys": s.BooleanField(required=False), "image_ocr": s.BooleanField(required=False)}, tag="AI")
    def patch(self, request):
        admin(request.user)
        d = request.data
        if d.get("feature"):
            if d["feature"] not in dict(FEATURES):
                raise Problem("There is no such feature.")
            f, _ = AiFeature.objects.get_or_create(feature=d["feature"])
            services.save(REGISTRY["ai-features"], request.user, {k: d[k] for k in ("key", "model", "enabled", "monthly_calls", "monthly_tokens") if k in d}, f)
        else:
            row, _ = Setting.objects.get_or_create(key="ai")
            row.value = {**row.value, **{k: bool(d[k]) for k in ("personal_keys", "image_ocr") if k in d}}
            row.save()
        return Response({"detail": "Saved."})


class Keys(APIView):
    @docs("ai_key_add", "Add a company key, or your own. The key is never shown again", {"name": s.CharField(), "provider": s.ChoiceField([p[0] for p in PROVIDERS]), "secret": s.CharField(), "base_url": s.CharField(required=False), "mine": s.BooleanField(required=False)}, tag="AI")
    def post(self, request):
        d, mine = request.data, bool(request.data.get("mine"))
        if mine and not service.allow_personal():
            raise Problem("Your administrator has not allowed personal AI keys.", code=403)
        if not mine:
            admin(request.user)
        if d.get("provider") not in dict(PROVIDERS):
            raise Problem("Choose a provider.", "provider")
        secret = str(d.get("secret") or "").strip()
        if len(secret) < 8 and d["provider"] != "compatible":
            raise Problem("Paste the whole key.", "secret")
        k = AiKey(name=str(d.get("name") or dict(PROVIDERS)[d["provider"]])[:80], provider=d["provider"], secret=secret, base_url=str(d.get("base_url") or ""), user=request.user if mine else None, created_by=request.user)
        REGISTRY["ai-keys"].clean(k, request.user, True)
        k.save()
        if mine:
            AiKey.objects.filter(user=request.user).exclude(pk=k.pk).delete()
        return Response(key_out(k), status=201)

    @docs("ai_key_mine", "Your own key, if you have one", tag="AI")
    def get(self, request):
        k = AiKey.objects.filter(user=request.user).first()
        return Response({"allowed": service.allow_personal(), "key": key_out(k) if k else None, "model": request.user.preferences.get("ai_model")})


class KeyOne(APIView):
    def find(self, request, pk):
        k = AiKey.objects.filter(pk=pk).first()
        if not k or (k.user_id and k.user_id != request.user.pk) or (not k.user_id and not Access.of(request.user).can("ai-keys", "update")):
            raise Http404
        return k

    @docs("ai_key_test", "Test a key and list its models", {}, tag="AI")
    def post(self, request, pk):
        limit(f"aikey:{request.user.pk}", 20)
        ok, text, models = service.test_key(self.find(request, pk))
        return Response({"ok": ok, "detail": text, "models": models})

    @docs("ai_key_delete", "Delete a key", tag="AI")
    def delete(self, request, pk):
        self.find(request, pk).delete()
        return Response(status=204)


# ---------------------------------------------------------------- assistant


def message(m):
    return {"id": m.pk, "role": m.role, "text": m.text, "at": m.at, **{k: m.data.get(k) for k in ("cites", "drafts", "filters", "ai", "note")}}


class Chat(APIView):
    @docs("chat_list", "This person's conversations", tag="AI")
    def get(self, request):
        return Response([{"id": c.pk, "title": c.title or "New conversation", "at": c.created_at} for c in Conversation.objects.filter(user=request.user).order_by("-id")[:30]])

    @docs("chat_send", "Ask the assistant", {"text": s.CharField(), "conversation": s.IntegerField(required=False), "screen": s.CharField(required=False)}, tag="AI")
    def post(self, request):
        text = str(request.data.get("text") or "").strip()[:4000]
        if not text:
            raise Problem("Type a question.", "text")
        limit(f"chat:{request.user.pk}", 60, 600)
        c = Conversation.objects.filter(user=request.user, pk=request.data["conversation"]).first() if request.data.get("conversation") else chat.start(request.user)
        if not c:
            raise Http404
        m = chat.answer(request.user, c, text, str(request.data.get("screen") or "")[:100])
        return Response({"conversation": c.pk, "message": message(m)})


class ChatOne(APIView):
    def find(self, request, pk):
        c = Conversation.objects.filter(user=request.user, pk=pk).first()
        if not c:
            raise Http404
        return c

    @docs("chat_read", "One conversation", tag="AI")
    def get(self, request, pk):
        c = self.find(request, pk)
        return Response({"id": c.pk, "title": c.title, "messages": [message(m) for m in c.messages.all()]})

    @docs("chat_delete", "Delete a conversation", tag="AI")
    def delete(self, request, pk):
        self.find(request, pk).delete()
        return Response(status=204)


# ---------------------------------------------------------------- helpers


class Summarise(APIView):
    @docs("ai_summary", "Summarise a record this person may open", {"resource": s.CharField(), "id": s.IntegerField(), "kind": s.CharField(required=False), "again": s.BooleanField(required=False)}, tag="AI")
    def post(self, request):
        d = request.data
        x = features.summarise(request.user, str(d.get("resource")), d.get("id") if str(d.get("id")).isdigit() else 0, str(d.get("kind") or ""), bool(d.get("again")))
        return Response({"text": x.text, "at": x.created_at, "source": {"resource": d["resource"], "id": d["id"]}})


class Monthly(APIView):
    @docs("ai_monthly_report", "Monthly HR report in words, from dashboard totals", {}, tag="AI")
    def post(self, request):
        return Response(features.monthly_report(request.user))


class DraftJob(APIView):
    @docs("ai_draft_job", "Draft a job description to edit", {"title": s.CharField(), "notes": s.CharField(required=False)}, tag="AI")
    def post(self, request):
        return Response(features.draft_job(request.user, str(request.data.get("title") or ""), str(request.data.get("notes") or "")))


class DraftExam(APIView):
    @docs("ai_draft_exam", "Draft exam questions for a person to check", {"exam": s.IntegerField(), "count": s.IntegerField(required=False), "notes": s.CharField(required=False)}, tag="AI")
    def post(self, request):
        x = Access.of(request.user).filter(REGISTRY["exams"], "update").filter(pk=request.data.get("exam") or 0).first()
        if not x:
            raise Http404
        try:
            count = max(1, min(int(request.data.get("count") or 20), 40))
        except (TypeError, ValueError):
            raise Problem("Enter a number.", "count") from None
        n = features.draft_exam(request.user, x, count, str(request.data.get("notes") or ""))
        return Response({"detail": f"{n} questions drafted. Read each one and check the marked answer.", "added": n})


class ParseResume(APIView):
    @docs("resume_parse", "Read a candidate's resume into fields to check", {"candidate": s.IntegerField()}, tag="AI")
    def post(self, request):
        c = Access.of(request.user).filter(REGISTRY["candidates"], "update").filter(pk=request.data.get("candidate") or 0).first()
        if not c:
            raise Http404
        if not c.resume_text:
            raise Problem("This candidate has no readable resume.", code=409)
        return Response(features.parse_resume(request.user, c.resume_text))


class Match(APIView):
    """The saved check of one application. Pressing the button looks at everything again."""

    def app(self, request, pk):
        a = Access.of(request.user)
        app = a.filter(REGISTRY["applications"]).select_related("candidate", "job").filter(pk=pk if str(pk).isdigit() else 0).first()
        if not app or not a.beyond_own("applications", "view"):
            raise Http404
        return app

    @docs("candidate_check", "What the resume check found for one applicant", tag="AI")
    def get(self, request):
        from talent import screening
        from talent.models import Screening

        return Response({"check": screening.show(Screening.objects.filter(application=self.app(request, request.GET.get("application"))).first())})

    @docs("candidate_match", "Check an applicant again: requirements, form against resume, and links", {"application": s.IntegerField()}, tag="AI")
    def post(self, request):
        from talent import screening

        app = self.app(request, request.data.get("application"))
        if not Access.of(request.user).can("applications", "process"):
            raise Problem("You do not have permission to check applicants.", code=403)
        audit.note("candidate match", str(app), model="talent.Application", object_id=app.pk)
        return Response({"check": screening.show(screening.run(app, request.user))})


class PlainReport(APIView):
    @docs("ai_report", "A report from a question in plain words", {"question": s.CharField()}, tag="AI")
    def post(self, request):
        if not Access.of(request.user).can("reports", "create"):
            raise Problem("You do not have permission to build reports.", code=403)
        return Response(features.plain_report(request.user, str(request.data.get("question") or "")))


OCR_USERS = ("employee-documents", "claims", "candidates", "education")


class Ocr(APIView):
    @docs("ocr_options", "Readers and kinds of document", tag="AI")
    def get(self, request):
        return Response({"adapters": ocr.available(request.user), "kinds": [{"key": k, "fields": [{"name": n, "label": label} for n, label in v]} for k, v in ocr.FIELDS.items()]})

    @docs("ocr_read", "Read an uploaded picture into fields to check", {"document": s.IntegerField(), "kind": s.CharField(), "adapter": s.CharField(required=False)}, tag="AI")
    def post(self, request):
        if not any(Access.of(request.user).can(k, "create") for k in OCR_USERS):
            raise Problem("You do not have permission to do this.", code=403)
        limit(f"ocr:{request.user.pk}", 40)
        doc = Document.objects.filter(pk=request.data.get("document") or 0).first()
        if not doc or not services.can_open(doc, request.user):
            raise Http404
        j = ocr.read(request.user, doc, str(request.data.get("kind")), str(request.data.get("adapter") or "tesseract"))
        return Response({"id": j.pk, "document": doc.pk, "text": j.text, "fields": [{"name": n, "label": label, "value": j.extracted.get(n, "")} for n, label in ocr.FIELDS[j.kind]]}, status=201)


class OcrSave(APIView):
    @docs("ocr_save", "Save the corrected fields", {"values": s.DictField()}, tag="AI")
    def post(self, request, pk):
        j = OcrJob.objects.filter(pk=pk, created_by=request.user).first()
        if not j:
            raise Http404
        return Response({"values": ocr.save(j, request.user, request.data.get("values")), "document": j.document_id})
