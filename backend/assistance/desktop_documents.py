"""Local PDF reading and encrypted, expiring document sessions."""
import base64, io, re, time, unicodedata
from PIL import Image
from . import sealed
PURPOSE = "document"
DOCUMENT_SECONDS = 7200
MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 1000
PAGE_TEXT_LIMIT = 20000
class DocumentError(Exception):
    pass

def _reader(data):
    import pypdf
    from pypdf.errors import PdfReadError

    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentError("document_encrypted")
        return reader
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError):
        raise DocumentError("document_invalid") from None

def is_pdf(data):
    return data[:5] == b"%PDF-"

def outline(reader):
    """The PDF's own bookmarks as [{title, page (1-based), level}], flattened in order."""
    rows = []

    def walk(items, level):
        for item in items:
            if isinstance(item, list):
                walk(item, level + 1)
                continue
            try:
                page = reader.get_destination_page_number(item) + 1
            except Exception:  # a bookmark without a usable destination is skipped, not fatal
                continue
            title = " ".join(str(getattr(item, "title", "") or "").split())[:200]
            if title and page >= 1:
                rows.append({"title": title, "page": page, "level": level})

    try:
        walk(reader.outline, 0)
    except Exception:
        return []
    return rows[:500]

def describe_pdf(data):
    """{pages, title, outline} of a PDF, or DocumentError."""
    if len(data) > MAX_BYTES:
        raise DocumentError("document_too_large")
    if not is_pdf(data):
        raise DocumentError("document_format_unsupported")
    reader = _reader(data)
    pages = len(reader.pages)
    if pages == 0:
        raise DocumentError("document_invalid")
    if pages > MAX_PAGES:
        raise DocumentError("document_too_large")
    title = ""
    try:
        title = " ".join(str((reader.metadata or {}).get("/Title") or "").split())[:200]
    except Exception:
        title = ""
    return {"pages": pages, "title": title, "outline": outline(reader)}

def image_document(upload_bytes):
    """A photo or screenshot of a page becomes a one-page PDF (scanned: no text layer)."""
    try:
        with Image.open(io.BytesIO(upload_bytes)) as source:
            if source.format not in {"JPEG", "PNG", "WEBP"}:
                raise DocumentError("document_format_unsupported")
            if source.width * source.height > 40_000_000:
                raise DocumentError("document_too_large")
            page = source.convert("RGB")
    except (OSError, Image.DecompressionBombError):
        raise DocumentError("document_invalid") from None
    output = io.BytesIO()
    page.save(output, format="PDF", resolution=150)
    return output.getvalue()

def readable(text):
    """(text, paragraphs) for reading aloud: words split by a hyphen at a line end are joined, lines of the same
    paragraph are joined, blank lines separate paragraphs. Nothing is reworded."""
    text = unicodedata.normalize("NFC", (text or "").replace("\r", "\n")).replace("­", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        lines = [" ".join(line.split()) for line in block.split("\n")]
        joined = " ".join(line for line in lines if line)
        if joined:
            paragraphs.append(joined)
    return "\n\n".join(paragraphs), paragraphs

def page_text(data, number):
    """The text layer of page [number] (1-based), as the PDF holds it."""
    reader = _reader(data)
    if not 1 <= number <= len(reader.pages):
        raise DocumentError("page_not_found")
    try:
        raw = reader.pages[number - 1].extract_text() or ""
    except Exception:
        raw = ""
    return raw[:PAGE_TEXT_LIMIT]

def has_text(text):
    """A page with fewer than 20 letters is treated as scanned (a page number alone is not a text layer)."""
    return sum(c.isalpha() for c in text or "") >= 20

def render(data, number, max_side=2048):
    """Page [number] as a JPEG of at most [max_side] pixels (pypdfium2, Google's PDFium)."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
        try:
            if not 1 <= number <= len(document):
                raise DocumentError("page_not_found")
            page = document[number - 1]
            width, height = page.get_size()
            scale = min(3.0, max_side / max(width, height, 1))
            picture = page.render(scale=scale).to_pil().convert("RGB")
        finally:
            document.close()
    except pdfium.PdfiumError:
        raise DocumentError("document_invalid") from None
    output = io.BytesIO()
    picture.save(output, format="JPEG", quality=88)
    return output.getvalue()

def search(data, query, transcribed=None, limit=20):
    """Pages whose text contains [query] (accents and case ignored), with a short excerpt: [{page, excerpt}]. Scanned
    pages count only once transcribed ([transcribed]: {page: text})."""
    def fold(value):
        return "".join(c for c in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(c))

    needle = fold(" ".join(query.split()))
    if len(needle) < 2:
        return []
    reader = _reader(data)
    hits = []
    for index in range(len(reader.pages)):
        number = index + 1
        try:
            text = (transcribed or {}).get(str(number)) or reader.pages[index].extract_text() or ""
        except Exception:
            continue
        flat, _ = readable(text)
        folded = fold(flat)
        position = folded.find(needle)
        if position < 0:
            continue
        start = max(0, position - 60)
        excerpt = flat[start:position + len(needle) + 80].strip()
        hits.append({"page": number, "excerpt": ("…" if start else "") + excerpt + "…"})
        if len(hits) >= limit:
            break
    return hits

def open_session(user, data, basis, locale, info, profile=None, epoch=None, fixture=None, private_test=False, name=""):
    token = sealed.new_token()
    state = {
        "user": user.pk, "profile": str(profile.pk) if profile else None, "epoch": epoch, "basis": basis,
        "fixture": fixture, "private_test": private_test, "locale": locale, "name": name[:120],
        "pages": info["pages"], "title": info["title"], "outline": info["outline"], "transcribed": {},
        "expires": time.time() + DOCUMENT_SECONDS,
        "pdf": None if fixture else base64.b64encode(data).decode("ascii"),
    }
    sealed.save(PURPOSE, token, state)
    return token

def load_session(token, user):
    return sealed.load(PURPOSE, token, user)

def save_session(token, state):
    sealed.save(PURPOSE, token, state)

def close_session(token):
    sealed.delete(PURPOSE, token)
