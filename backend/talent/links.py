"""Finds the links in a resume and looks whether they are real. Only public pages are opened, and nothing signs in anywhere."""
import datetime
import io
import json
import re
from html import unescape
from urllib.parse import urlsplit

import httpx
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core import net
from core.errors import Problem

MOST = 12
# These sites refuse automatic visitors or need an account, so a person opens them.
BY_HAND = ("linkedin.com", "naukri.com", "indeed.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "glassdoor.co.in", "glassdoor.com", "wa.me", "whatsapp.com")
STORES = ("play.google.com", "apps.apple.com")
APP_HOSTS = (".vercel.app", ".netlify.app", ".github.io", ".web.app", ".firebaseapp.com", ".herokuapp.com", ".onrender.com", ".pages.dev", ".streamlit.app", ".hf.space", ".railway.app", ".fly.dev")
ADDRESS = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>()\[\]{}\"'|,]+|\b(?:github\.com|gitlab\.com|bitbucket\.org|linkedin\.com|play\.google\.com|apps\.apple\.com)/[^\s<>()\[\]{}\"'|,]+|\b[\w-]+(?:\.[\w-]+)?" + "(?:" + "|".join(re.escape(h) for h in APP_HOSTS) + r")(?:/[^\s<>()\[\]{}\"'|,]*)?")
NOT_THERE = re.compile(r"(?i)\b(404|page not found|site not found|not found|there isn't a github pages site|deployment_not_found|no such app|application error|domain (?:name )?(?:is|may be) for sale|buy this domain|account suspended)\b")
ROBOT_TEST = re.compile(r"(?i)client challenge|just a moment|attention required|are you (?:a )?(?:human|robot)|verify (?:that )?you are human|captcha|security check|access denied|enable javascript and cookies")
AGAIN = {1: datetime.timedelta(hours=1), 2: datetime.timedelta(hours=24)}  # after the first and second failure
TRIES = 3


def clean(url):
    url = unescape(str(url)).strip().rstrip(".,;:!*").replace("\u200b", "")
    if not url or url.lower().startswith(("mailto:", "tel:")):
        return ""
    if "://" not in url:
        url = f"https://{url}"
    try:
        p = urlsplit(url)
        host = p.hostname
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not host or "." not in host or len(url) > 500:
        return ""
    return url.split("#")[0].rstrip("/")


def unique(urls):
    out: dict = {}
    for u in urls:
        if u := clean(u):
            out.setdefault(re.sub(r"^https?://(www\.)?", "", u.lower()), u)
    return list(out.values())[:MOST]


def in_resume(doc, text):
    """Links that can be read, and links behind words such as “Portfolio”."""
    found = ADDRESS.findall(text or "")
    try:
        data = doc.file.open("rb").read()
        if doc.content_type == "application/pdf":
            from pypdf import PdfReader

            for page in PdfReader(io.BytesIO(data)).pages[:15]:
                for a in page.get("/Annots") or []:
                    act = a.get_object().get("/A")
                    if act and act.get_object().get("/URI"):
                        found.append(str(act.get_object()["/URI"]))
        elif doc.content_type.endswith("wordprocessingml.document"):
            from docx import Document

            found += [r.target_ref for r in Document(io.BytesIO(data)).part.rels.values() if r.reltype.endswith("/hyperlink") and r.is_external]
    except Exception:  # noqa: S110 - a damaged file must not stop an application; the links in the text are kept
        pass
    return unique(found)


def on(host, names):
    return any(host == n or host.endswith(f".{n}") for n in names)


def kind(url):
    p = urlsplit(url)
    host, parts = (p.hostname or "").removeprefix("www."), [x for x in p.path.split("/") if x]
    if on(host, BY_HAND):
        return "by_hand"
    if host == "github.com":
        return "repo" if len(parts) >= 2 else "github_user" if parts else "web"
    if host in ("gitlab.com", "bitbucket.org") and len(parts) >= 2:
        return "code"
    if host in STORES:
        return "store"
    return "app" if host.endswith(APP_HOSTS) else "web"


def text_of(html):
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    about = re.search(r"(?is)<meta[^>]+name=[\"']description[\"'][^>]+content=[\"'](.*?)[\"']", html)
    body = re.sub(r"(?s)<[^>]+>", " ", re.sub(r"(?is)<(script|style|svg|noscript)\b.*?</\1>", " ", html))
    title_ = " ".join(unescape(title.group(1)).split())[:200] if title else ""
    return title_, " ".join(unescape(f"{title_}. {about.group(1) if about else ''} {body}").split())[:3000]


# ---------------------------------------------------------------- one look. Each returns (result, note, facts, text)
# ok: it is there. gone: it is not there. unsure: the site did not let us see.


def github(path, accept="application/vnd.github+json"):
    from core.models import Connector

    c = Connector.objects.filter(kind="github", enabled=True).first()
    head = {"Accept": accept, "User-Agent": "link-check", **({"Authorization": f"Bearer {c.secret}"} if c and c.secret else {})}
    status, _, body, headers = net.fetch(f"https://api.github.com/{path}", head)
    if status in (403, 429):
        raise Busy
    return status, body, headers


class Busy(Exception):
    pass


def look_repo(url):
    owner, name = [x for x in urlsplit(url).path.split("/") if x][:2]
    name = name.removesuffix(".git")
    if not re.fullmatch(r"[\w.-]+", owner) or not re.fullmatch(r"[\w.-]+", name):
        return "gone", "This is not the address of a repository.", {}, ""
    status, body, _ = github(f"repos/{owner}/{name}")
    if status == 404:
        there = github(f"users/{owner}")[0] == 200
        return "gone", "The GitHub account exists, but this repository is private or does not exist." if there else "There is no such account or repository on GitHub.", {}, ""
    if status != 200:
        return "unsure", f"GitHub answered {status}.", {}, ""
    r = json.loads(body)
    if r.get("private"):  # only a key with too many rights could see this
        return "gone", "The repository is private.", {}, ""
    f = {"owner": owner, "fork": bool(r.get("fork")), "empty": not r.get("size"), "language": r.get("language") or "", "stars": r.get("stargazers_count", 0), "created": str(r.get("created_at", ""))[:10], "pushed": str(r.get("pushed_at", ""))[:10], "commits": 0, "readme": 0}
    readme = ""
    if not f["empty"]:
        status, body, headers = github(f"repos/{owner}/{name}/commits?per_page=1")
        last = re.search(r"[?&]page=(\d+)>; rel=\"last\"", headers.get("link", ""))
        f["commits"] = int(last.group(1)) if last else len(json.loads(body)) if status == 200 else 0
        status, body, _ = github(f"repos/{owner}/{name}/readme", "application/vnd.github.raw+json")
        readme = body if status == 200 else ""
        f["readme"] = len(readme)
    about = f"Repository {name}. {r.get('description') or ''} Language: {f['language']}. {f['commits']} commits. {'A copy of another repository. ' if f['fork'] else ''}{readme}"
    return "ok", "Public repository.", f, about[:3000]


def look_user(url):
    who = [x for x in urlsplit(url).path.split("/") if x][0]
    if not re.fullmatch(r"[\w-]+", who):
        return "gone", "This is not the address of a GitHub account.", {}, ""
    status, body, _ = github(f"users/{who}")
    if status == 404:
        return "gone", "There is no such GitHub account.", {}, ""
    if status != 200:
        return "unsure", f"GitHub answered {status}.", {}, ""
    u = json.loads(body)
    status, body, _ = github(f"users/{who}/repos?per_page=100&sort=pushed&type=owner")
    own = [r for r in json.loads(body) if not r.get("fork") and r.get("size")] if status == 200 else []
    f = {"own": len(own), "public": u.get("public_repos", 0), "created": str(u.get("created_at", ""))[:10]}
    return "ok", f"Public account with {len(own)} own repositories.", f, "GitHub account. Own repositories: " + "; ".join(f"{r['name']} ({r.get('language') or 'no language'}): {r.get('description') or ''}" for r in own[:30])[:3000]


def look_page(url):
    status, end, body, _ = net.fetch(url)
    if status in (404, 410):
        return "gone", "The page does not exist.", {}, ""
    if status in (401, 403, 429, 451, 999):
        return "unsure", "The site does not let a program look. Open it yourself.", {}, ""
    if status >= 400:
        return "gone", f"The site answers with an error ({status}).", {}, ""
    if re.search(r"/(users/)?(sign_in|login|signin)\b|/account/signin", urlsplit(end).path) and not re.search(r"(?i)login|sign_?in", urlsplit(url).path):
        return "gone" if kind(url) == "code" else "unsure", "It asks for a login, so it is not public.", {}, ""
    title, text = text_of(body)
    if ROBOT_TEST.search(title) or len(text) < 400 and ROBOT_TEST.search(text):
        return "unsure", "The site does not let a program look. Open it yourself.", {}, ""
    if NOT_THERE.search(title) or len(text) < 400 and NOT_THERE.search(text):
        return "gone", "The address answers, but the page says that nothing is there.", {"title": title}, ""
    thin = len(text) < 120
    return "ok", "The page opens, but shows little text without a browser." if thin else "The page opens.", {"title": title, "thin": thin}, text


def look(url):
    try:
        return {"repo": look_repo, "github_user": look_user}.get(kind(url), look_page)(url)
    except Busy:
        return "unsure", "GitHub allows no more questions this hour. It is tried again.", {}, ""
    except net.NoSuchSite:
        return "gone", "There is no website with this name.", {}, ""
    except Problem as e:
        return ("gone", "It points to a private network, so nobody outside can open it.", {}, "") if "internal" in e.message else ("unsure", e.message, {}, "")
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):
        return "gone", "The site did not answer.", {}, ""
    except (ValueError, KeyError):
        return "unsure", "The answer could not be read.", {}, ""


# ---------------------------------------------------------------- looking more than once


def fails(link):
    n = 0
    for c in reversed(link["checks"]):
        if c["result"] == "ok":
            break
        n += 1
    return n


def due(link):
    """When to look again, or None when this link is settled. A failure counts only after three looks on two days."""
    if link["kind"] == "by_hand" or link.get("fixed"):
        return None
    if not link["checks"]:
        return timezone.now()
    last, n = parse_datetime(link["checks"][-1]["at"]), fails(link)
    if n:
        return last + AGAIN[n] if n < TRIES else None
    return last + AGAIN[2] if len(link["checks"]) < 2 else None


def state(link):
    if link["kind"] == "by_hand":
        return "by_hand"
    if not link["checks"]:
        return "waiting"
    if not fails(link):
        return "ok"
    if due(link):
        return "failing"
    return "gone" if link["checks"][-1]["result"] == "gone" else "unsure"


def check(link, now=None):
    now = now or timezone.now()
    result, note, facts, text = look(link["url"])
    row = {"at": now.isoformat(), "result": result, "note": note}
    # Pressing the button several times in a row is still one look.
    if link["checks"] and now - parse_datetime(link["checks"][-1]["at"]) < datetime.timedelta(minutes=45):
        link["checks"][-1] = row
    else:
        link["checks"] = [*link["checks"], row][-6:]
    if result == "ok":
        if text != link.get("text"):
            link.pop("read", None)
        link["facts"], link["text"] = facts, text
    return link
