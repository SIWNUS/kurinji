"""Reads text from resumes, and finds simple facts without AI."""
import io
import re


def extract_text(doc):
    try:
        data = doc.file.open("rb").read()
        if doc.content_type == "application/pdf":
            from pypdf import PdfReader

            text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages[:15])
        elif doc.content_type.endswith("wordprocessingml.document"):
            from docx import Document

            text = "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
        elif doc.content_type.startswith("text/"):
            text = data.decode("utf-8", "replace")
        else:
            return ""
    except Exception:  # a damaged file must not stop an application
        return ""
    return text.replace("\x00", "")[:60000]


def basic_facts(text):
    """Email, phone and years of experience by pattern. Used when no AI key is set."""
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    phone = re.search(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}", text)
    years = re.search(r"(\d{1,2}(?:\.\d)?)\+?\s*years", text, re.I)
    name = next((ln.strip() for ln in text.splitlines() if re.fullmatch(r"[A-Za-z][A-Za-z. ]{3,50}", ln.strip())), "")
    return {"name": name.title(), "email": email.group(0) if email else "", "phone": phone.group(0) if phone else "", "experience_years": years.group(1) if years else ""}
