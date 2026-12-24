"""Turns an existing letter (scan, photo, PDF or Word file) into a template: same words, with placeholders where a person's details stood."""
import difflib
import io
import re

from django.utils.html import escape

from .db import atomic
from .errors import Problem
from .letters import clean_html, clean_look
from .models import LetterTemplate

# What can stand in a letter, in the words HR sees.
PLACES = [("employee_name", "Name of the person"), ("employee_code", "Staff code"), ("designation", "Job title"), ("department", "Department"), ("site", "Workplace"), ("grade", "Grade"), ("manager", "Manager"), ("joined_on", "Joining date"), ("probation_end", "End of probation"), ("confirmed_on", "Confirmed from"), ("left_on", "Last working day"),
          ("date", "Date of the letter"), ("annual_ctc", "Yearly CTC"), ("salary_table", "Table of the salary"), ("company", "Company"), ("company_address", "Address of the company"), ("signatory_name", "Who signs"), ("signatory_title", "Title of who signs"), ("birth_date", "Date of birth"), ("parent_name", "Father's or mother's name"),
          ("aadhaar", "Aadhaar, last four digits"), ("uan", "UAN, last four digits"), ("esi_number", "ESI number, last four digits"), ("lin", "Labour identification number"), ("employment_type", "Kind of employment"), ("skill", "Skill category"), ("duties", "Duties"), ("social_security", "Social security cover"), ("details", "Details typed for each letter"),
          ("candidate_name", "Name of the candidate"), ("joining_on", "Joining date in an offer"), ("expires_on", "Offer open until")]
KNOWN = {k for k, _ in PLACES}
MONTH = "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
DATE = rf"(?:\d{{1,2}}(?:st|nd|rd|th)?[\s,.\-/]+(?:{MONTH})[\s,.\-/]+\d{{4}}|(?:{MONTH})\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}|\d{{1,2}}[/.\-]\d{{1,2}}[/.\-]\d{{4}})"
MONEY = r"(?:₹|rs\.?|inr)\s*[\d,]{4,}(?:\.\d{1,2})?(?:\s*/-)?"


# ---------------------------------------------------------------- reading


def tidy_marks(html):
    """A printed template that comes back as a scan still has its placeholders, perhaps misread."""
    def fix(m):
        word = re.sub(r"\W+", "_", m.group(1).strip().lower()).strip("_")
        near = difflib.get_close_matches(word, KNOWN | {"terms", "start", "end", "effective_from", "effective_to", "change_summary", "last_day", "respond_by", "reason"}, 1, 0.8)
        return f"{{{{ {near[0]} }}}}" if near else m.group(0)
    return re.sub(r"[{(\[]{2}\s*([A-Za-z][\w ]{1,30}?)\s*[})\]]{2}", fix, html)


def from_word(data):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH as A

    d, out, item = Document(io.BytesIO(data)), [], False
    side = {A.CENTER: "center", A.RIGHT: "right", A.JUSTIFY: "justify"}

    def runs(p):
        text = ""
        for r in p.runs:
            t = escape(r.text).replace("\n", "<br>")
            for on, tag in ((r.underline, "u"), (r.italic, "em"), (r.bold, "strong")):
                if on and t.strip():
                    t = f"<{tag}>{t}</{tag}>"
            text += t
        return re.sub(r"</(strong|em|u)>(\s*)<\1>", r"\2", text)

    for block in d.iter_inner_content():
        if hasattr(block, "rows"):
            rows = "".join("<tr>" + "".join(f"<td>{'<br>'.join(runs(p) for p in c.paragraphs)}</td>" for c in r.cells) + "</tr>" for r in block.rows)
            out.append(f"<table>{rows}</table>")
            continue
        text, style = runs(block), (block.style.name or "").lower() if block.style else ""
        if not text.strip():
            continue
        if "list" in style:
            tag = "ol" if "number" in style else "ul"
            if item == tag:
                out[-1] = out[-1][: -len(f"</{tag}>")] + f"<li>{text}</li></{tag}>"
            else:
                out.append(f"<{tag}><li>{text}</li></{tag}>")
            item = tag
            continue
        item = False
        tag = "h2" if style.startswith(("heading", "title")) else "p"
        cls = side.get(block.alignment)
        out.append(f"<{tag}{f' class="{cls}"' if cls else ''}>{text}</{tag}>")
    return "".join(out)


def paragraphs(lines):
    """Lines as (text, left, right, height, gap above) with positions from 0 to 1, joined to the paragraphs they were."""
    if not lines:
        return ""
    left, right = min(x[1] for x in lines), max(x[2] for x in lines)
    width, heights = max(right - left, 0.01), sorted(x[3] for x in lines)
    usual = heights[len(heights) // 2] or 1
    out, open_, before = [], None, None

    def kind(x):
        mid, room = (x[1] + x[2]) / 2 - (left + right) / 2, x[2] - x[1]
        page = (x[1] + x[2]) / 2 - 0.5
        if room < width * 0.8 and min(abs(mid), abs(page)) < width * 0.04 and x[1] - left > width * 0.08:
            return "center"
        if x[1] - left > width * 0.5 and right - x[2] < width * 0.05:
            return "right"
        return ""

    for x in lines:
        side, big = kind(x), x[3] > usual * 1.35 and len(x[0]) < 90
        bullet = re.match(r"^(?:[•●▪◦*-]|\(?[a-z0-9ivx]{1,4}[.)])\s+", x[0], re.I)
        same = open_ and not big and not open_["big"] and side == open_["side"] and x[4] < 0.9 and not bullet
        if same:
            # A line that ends well before the margin was ended on purpose.
            open_["text"] += ("<br>" if side or right - before[2] > width * 0.22 else " ") + escape(x[0])
        else:
            open_ = {"text": escape(x[0]), "side": side, "big": big}
            out.append(open_)
        before = x
    return "".join(f"<{'h2' if p['big'] else 'p'}{f' class="{p['side']}"' if p['side'] else ''}>{p['text']}</{'h2' if p['big'] else 'p'}>" for p in out)


def from_scan(images):
    """Tesseract with the place of every line, so that headings, centred lines and paragraphs stay as they are."""
    import pytesseract

    have = set(pytesseract.get_languages())
    lang, html, sure = "+".join(x for x in ("eng", "tam", "hin") if x in have) or "eng", "", []
    for im in images:
        im = im.convert("L")
        d = pytesseract.image_to_data(im, lang=lang, timeout=60, output_type=pytesseract.Output.DICT)
        rows = {}
        for i, word in enumerate(d["text"]):
            if word.strip():
                rows.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(i)
                sure.append(float(d["conf"][i]))
        lines, last = [], None
        for at in sorted(rows, key=lambda k: min(d["top"][i] for i in rows[k])):
            ids = rows[at]
            top, bottom = min(d["top"][i] for i in ids), max(d["top"][i] + d["height"][i] for i in ids)
            tall = sorted(d["height"][i] for i in ids)[len(ids) // 2]
            lines.append((" ".join(d["text"][i].strip() for i in sorted(ids, key=lambda i: d["left"][i])), min(d["left"][i] for i in ids) / im.width, max(d["left"][i] + d["width"][i] for i in ids) / im.width, tall, (top - last) / max(tall, 1) if last is not None else 9))
            last = bottom
        html += paragraphs(lines)
    return html, round(sum(sure) / len(sure)) if sure else 0


def from_pdf(data):
    """The text of a PDF that was not scanned. Empty when it is only pictures."""
    import pypdf

    html = ""
    for p in pypdf.PdfReader(io.BytesIO(data)).pages[:10]:
        text = p.extract_text(extraction_mode="layout") or ""
        rows = [x.rstrip() for x in text.splitlines()]
        most, lines, gap = max((len(x) for x in rows), default=0), [], 9
        for x in rows:
            if not x.strip():
                gap = 9
                continue
            words = x.strip()
            lines.append((re.sub(r"\s{2,}", " ", words), (len(x) - len(words)) / most, len(x) / most, 1, gap))
            gap = 0
        html += paragraphs(lines)
    return html


def read(doc, user):
    """Returns the letter as HTML and a note on how it was read."""
    from ai import ocr

    data = doc.file.open("rb").read()
    html, note = "", ""
    if doc.content_type.endswith("wordprocessingml.document"):
        html, note = from_word(data), "Read from the Word file."
    else:
        if doc.content_type == "application/pdf":
            html, note = from_pdf(data), "Read from the text of the PDF."
        if len(re.sub(r"<[^>]+>|\s", "", html)) < 40:
            try:
                html, sure = from_scan(ocr.pages(doc))
            except Problem:
                raise
            except Exception as e:
                raise Problem("The text reader could not read this. Take a sharper picture, straight from above.") from e
            note = f"Read from the picture, {sure}% sure. Compare it with the original word by word." if sure >= 80 else f"This picture is hard to read ({sure}% sure). A sharper scan gives a better copy."
    html = tidy_marks(clean_html(ocr.hide_numbers(html)))
    if len(re.sub(r"<[^>]+>|\s", "", html)) < 20:
        raise Problem("No text could be read. Use a sharper scan, or the Word file.", "file")
    return html, note


# ---------------------------------------------------------------- whose details are these?


def plain(html):
    import html as h

    return h.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br>|</p>|</h\d>|</td>|</li>", "\n", html)))


def find(html):
    """Words that belong to one person or date, with the placeholder that fits. HR confirms each one."""
    from org.models import Company, Department, Designation, Site

    text, out = plain(html), {}

    def add(words, place):
        words = " ".join(str(words or "").split()).strip(" ,.;:")
        if len(words) > 2 and words not in out and "{{" not in words and words in " ".join(text.split()):
            out[words] = place

    name = r"((?:[A-Z][A-Za-z']*\.?)(?:[ \t]+[A-Z][A-Za-z']*\.?){0,4})"
    title = r"(?:(?:Mr|Ms|Mrs|Miss|Shri|Smt|Dr)\.?[ \t]*(?:/[ \t]*(?:Mr|Ms|Mrs)\.?[ \t]*)*)"
    for pat in (rf"Dear[ \t]+{title}?{name}", rf"\bName[ \t]*[:\-][ \t]*{title}?{name}", rf"\bTo,?[ \t]*\n+[ \t]*{title}?{name}", rf"\b{title}{name}"):
        for m in re.finditer(pat, text):
            if m.group(1).split()[0].lower() not in ("sir", "madam", "candidate", "employee", "team", "all"):
                add(m.group(1), "employee_name")
    for m in re.finditer(r"(?:(?:employee|emp|staff)\.?\s*(?:code|no|id|number)\.?|e\.?\s*code)\s*[:.\-]?\s*([A-Z]{0,5}[-/]?\d{2,8})", text, re.I):
        add(m.group(1), "employee_code")
    for c in Company.objects.all():
        for n in (c.legal_name, c.name):
            if n and re.search(rf"\b{re.escape(n)}\b", text):
                add(n, "company")
        if c.signatory_name and c.signatory_name in text:
            add(c.signatory_name, "signatory_name")
    m = re.search(r"\n[ \t]*for[ \t]+(?:M/s\.?[ \t]*)?([A-Z][^\n]{3,80}?(?:limited|ltd|llp|pvt|private|company|co|corporation|industries|group)\b\.?[^\n]{0,10})\n", f"{text}\n", re.I)
    if m:
        add(m.group(1), "company")
    for m in re.finditer(r"(?:position|post|role|designation|capacity|appoint(?:ed|ment)?(?:\s+you)?|working|employed)\s*(?:of|as|:|is)?\s*(?:an?\s+|the\s+)?[\"“']?([A-Z][A-Za-z&/. -]{2,50}?)[\"”']?(?=\s+(?:in|at|with|on|from|of|w\.e\.f|for)\b|[,.;\n(])", text):
        if m.group(1).split()[0].lower() not in ("we", "you", "the", "letter", "of"):
            add(m.group(1), "designation")
    for model, place in ((Designation, "designation"), (Department, "department"), (Site, "site")):
        for n in sorted(model.objects.values_list("name", flat=True), key=len, reverse=True):
            if len(n) > 3 and re.search(rf"\b{re.escape(n)}\b", text) and not any(n in x for x in out):
                add(n, place)
    for m in re.finditer(DATE, text, re.I):
        near = text[max(0, m.start() - 70): m.start()].lower()
        line = text[text.rfind("\n", 0, m.start()) + 1: m.end()].lower()
        place = "probation_end" if re.search(r"probation|training", near) and re.search(r"\b(until|till|to|ends?|up ?to|on)\b\W*$", near) else "birth_date" if re.search(r"birth|\bdob\b|born", near) else "joined_on" if re.search(r"join|effect|w\.?e\.?f|from|commenc|start", near) else "expires_on" if re.search(r"before|by\W*$|valid", near) else "date" if re.fullmatch(rf"\W*(?:dated?\W*)?{DATE}", line.strip(), re.I) else ""
        if place:
            add(m.group(0), place)
    for m in re.finditer(MONEY, text, re.I):
        near = text[max(0, m.start() - 110): m.end() + 40].lower()
        if re.search(r"ctc|cost to (?:the )?company|per annum|p\.a|annual|yearly|a year", near):
            add(m.group(0), "annual_ctc")
    m = re.search(rf"(?:s/o|d/o|son of|daughter of|father'?s name)\s*[:.]?\s*{title}?{name}", text, re.I)
    if m:
        add(m.group(1), "parent_name")
    return [{"words": k, "place": v} for k, v in out.items()]


def put(html, swaps):
    """Longest words first, and only in the text, never inside a tag."""
    for x in sorted(swaps, key=lambda x: -len(x["words"])):
        words = re.escape(escape(" ".join(x["words"].split()))).replace(r"\ ", r"(?:\s|<br>)+")
        edge = (r"(?<![\w{])" if x["words"][0].isalnum() else "") , (r"(?![\w}])" if x["words"][-1].isalnum() else "")
        parts = re.split(r"(\{\{.*?\}\}|<(?!br>)[^>]*>)", html)
        html = "".join(p if i % 2 else re.sub(f"{edge[0]}{words}{edge[1]}", f"{{{{ {x['place']} }}}}", p) for i, p in enumerate(parts))
    return html


def save(user, doc, *, key, name, subject, html, swaps, company=None, look=None, signature=True):
    """Adds the template, in use at once for this company or for all. The uploaded letter is somebody's, so it is deleted."""
    from django.utils.text import slugify

    clean = [{"words": str(x.get("words", "")).strip(), "place": x.get("place")} for x in swaps if isinstance(x, dict) and str(x.get("words", "")).strip()]
    if any(x["place"] not in KNOWN for x in clean):
        raise Problem("Choose what each marked word stands for.", "swaps")
    old = LetterTemplate.objects.filter(key=key).order_by("-version").first() if key else None
    if not old and len(name.strip()) < 3:
        raise Problem("Give the letter a name.", "name")
    key = key if old else slugify(name)[:60]
    if not old and LetterTemplate.objects.filter(key=key).exists():
        raise Problem("There is already a letter with this name. Choose it in the list instead.", "name")
    subject = put(subject.strip() or (old.subject if old else name), clean)[:200]
    with atomic():
        LetterTemplate.objects.filter(key=key, company=company, active=True).update(active=False)
        t = LetterTemplate.objects.create(key=key, name=old.name if old else name.strip()[:120], stage=old.stage if old else "Imported", subject=subject, body=clean_html(put(html, clean)), look=clean_look(look), company=company, version=old.version + 1 if old else 1,
                                          active=True, requires_signature=signature, created_by=user)
        if doc:
            doc.file.delete(save=False)
            doc.delete()
    return t
