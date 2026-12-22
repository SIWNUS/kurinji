"""Policy search. Text is split at its headings, stored with who may read it, and filtered by access before anything is ranked."""
import hashlib
import math
import re

from celery import shared_task
from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db.models import Q
from pgvector.django import CosineDistance

from core.access import Access
from core.db import atomic, in_practice, on_commit
from core.resources import REGISTRY

from .models import Chunk

DIMS = 384
SOURCES = {"policies": "Policy", "articles": "Help article", "guides": "Screen guide", "announcements": "Circular"}


# ---------------------------------------------------------------- embeddings


def words(text):
    return re.findall(r"[^\W_]+", text.lower())


def local_embedding(text):
    """A hashed bag of words and word parts. It needs no provider and never leaves the server."""
    v = [0.0] * DIMS
    ws = words(text)
    grams = ws + [f"{a} {b}" for a, b in zip(ws, ws[1:])] + [w[i:i + 4] for w in ws if len(w) > 4 for i in range(len(w) - 3)]
    for g in grams:
        h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "big")
        v[h % DIMS] += (1 if h >> 63 else -1) * (0.4 if len(g) == 4 and " " not in g else 1)
    n = math.sqrt(sum(x * x for x in v)) or 1
    return [x / n for x in v]


def embed(texts):
    """Uses the provider chosen for policy search when there is one. Otherwise, or if it fails, the local method."""
    from . import service

    try:
        found = None if in_practice() else service.embeddings(texts, DIMS)
    except service.AiProblem:
        found = None
    if found:
        return found
    return [local_embedding(t) for t in texts], "local"


# ---------------------------------------------------------------- indexing


def sections(body, limit=1400):
    """Splits at # headings, and long sections at paragraphs. Returns (heading, text)."""
    out, heading, lines = [], "", []

    def flush():
        text = "\n".join(lines).strip()
        while text:
            cut = len(text) if len(text) <= limit else max(text.rfind("\n", 0, limit), text.rfind(". ", 0, limit) + 1, 0) or limit
            out.append((heading, text[:cut].strip()))
            text = text[cut:].strip()

    for line in body.splitlines():
        m = re.match(r"#{1,4}\s+(.*)", line)
        if m:
            flush()
            heading, lines = m.group(1).strip(), []
        else:
            lines.append(line)
    flush()
    return out


def content(source, obj):
    """(title, body, readable now)"""
    if source == "policies":
        return f"{obj.title} (version {obj.version})", obj.body, obj.published and not obj.superseded
    if source == "guides":
        steps = "\n".join(f"{i}. {s}" for i, s in enumerate(obj.steps, 1))
        return obj.title, f"{obj.purpose}\n{steps}\n" + "\n".join(map(str, obj.mistakes)), obj.published
    return obj.title, obj.body, obj.published


@shared_task
def index_now(source, pk, practice=False):
    from core.db import use_db

    with use_db("practice" if practice else "default"):
        obj = REGISTRY[source].model.objects.filter(pk=pk).first()
        rows = []
        if obj:
            title, body, live = content(source, obj)
            parts = sections(body) if live else []
            if parts:
                vectors, model = embed([f"{title}\n{h}\n{t}" for h, t in parts])
                tags = {n: list(getattr(obj, n).values_list("pk", flat=True)) if hasattr(obj, n) else [] for n in ("companies", "sites", "departments")}
                roles = [obj.role.key] if getattr(obj, "role_id", None) else []
                rows = [Chunk(source=source, source_id=pk, title=title, section=h, text=t, roles=roles, embedding=v, embedding_model=model, **tags) for (h, t), v in zip(parts, vectors)]
        with atomic():
            Chunk.objects.filter(source=source, source_id=pk).delete()
            Chunk.objects.bulk_create(rows)
        return len(rows)


def index_later(source, pk):
    practice = in_practice()
    on_commit(lambda: index_now.delay(source, pk, practice))


def reindex_all():
    n = 0
    for source in SOURCES:
        for pk in REGISTRY[source].model.objects.values_list("pk", flat=True):
            n += index_now(source, pk, in_practice())
    return n


# ---------------------------------------------------------------- retrieval


def readable(user):
    """Only chunks of documents this person can open. The same rule as the document's own page, applied before any search."""
    access = Access.of(user)
    q = Q(pk__in=[])
    for source in SOURCES:
        r = REGISTRY.get(source)
        if r and access.can(r):
            q |= Q(source=source, source_id__in=access.filter(r).order_by().values("pk"))
    tags = Q(roles=[])
    for role in access.roles:
        tags |= Q(roles__contains=[role])
    e = user.employee
    if e and not access.beyond_own("policies", "view"):
        for name, value in (("companies", e.company_id), ("sites", e.site_id), ("departments", e.department_id)):
            tags &= Q(**{name: []}) | Q(**{f"{name}__contains": [value]})
    return Chunk.objects.filter(q).filter(tags)


def search(user, question, limit=6):
    """Keyword and meaning searches are ranked separately, then combined, so each covers for the other."""
    base = readable(user)
    vector = SearchVector("title", weight="A", config="english") + SearchVector("section", weight="A", config="english") + SearchVector("text", weight="B", config="english")
    terms = [w for w in words(question) if len(w) > 2][:20]
    score: dict[int, float] = {}
    found: dict[int, Chunk] = {}
    if terms:
        query = SearchQuery(" OR ".join(terms), search_type="websearch", config="english")
        for i, c in enumerate(base.annotate(v=vector, rank=SearchRank(vector, query)).filter(v=query).order_by("-rank")[:20]):
            score[c.pk], found[c.pk] = score.get(c.pk, 0) + 1 / (10 + i), c
    [near], model = embed([question])
    for i, c in enumerate(base.filter(embedding_model=model).annotate(d=CosineDistance("embedding", near)).filter(d__lt=0.8 if model == "local" else 0.65).order_by("d")[:20]):
        score[c.pk], found[c.pk] = score.get(c.pk, 0) + 1 / (10 + i), c
    return [found[k] for k in sorted(score, key=lambda k: -score[k])[:limit]]


def cite(c):
    url = {"policies": f"/policies/{c.source_id}", "articles": f"/help/{c.source_id}", "guides": "/help", "announcements": f"/announcements/{c.source_id}"}[c.source]
    return {"title": c.title, "section": c.section, "source": SOURCES[c.source], "url": url}
