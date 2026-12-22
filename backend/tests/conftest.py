"""People and helpers for the tests that go module by module."""
import pytest
from django.core.cache import cache
from django.utils import timezone


@pytest.fixture
def fresh(monkeypatch):
    """Work meant for after the commit runs at once, and nothing is left in the cache."""
    from .test_outside import instant

    cache.clear()
    instant(monkeypatch)


@pytest.fixture
def today():
    return timezone.localdate()


@pytest.fixture
def hr(web, w):
    return web(w.user(None, "hr_exec", everywhere=True))


@pytest.fixture
def head(web, w):
    return web(w.approver)


@pytest.fixture
def rec(web, w):
    return web(w.user(None, "recruiter", everywhere=True))


def decide(web, resource, pk, *users, status="approved"):
    """Each person approves what waits for them, until the request is finished."""
    from core.resources import REGISTRY

    r = REGISTRY[resource]
    for _ in range(6):
        for u in users:
            c = web(u)
            for t in c.read("approvals/")["results"]:
                if (t["resource"], t["object"]) == (resource, pk):
                    c.send("post", f"approvals/{t['id']}/", {"decision": "approved", "comment": "Fine"})
        o = r.model.objects.get(pk=pk)
        if o.status == status:
            return o
    raise AssertionError(f"{resource} {pk} is still {o.status}")


@pytest.fixture
def ok(web, w):
    """Approves any request with every kind of approver this company has."""
    top = w.user(w.employee(), "manager", "employee", "management")
    people = [w.approver, w.preparer, w.user(None, "payroll", everywhere=True), w.user(None, "hr_exec", everywhere=True), top]

    def run(resource, pk, *extra, **kw):
        return decide(web, resource, pk, *extra, *people, **kw)

    return run


def place(w, **kw):
    return {"company": w.company.pk, "site": w.site.pk, "department": w.department.pk, "designation": w.designation.pk, **kw}


def png(name="x.png"):
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(b, "PNG")
    return SimpleUploadedFile(name, b.getvalue(), "image/png")
