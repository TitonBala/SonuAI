from core.storage.paths import get_config_path
# actions/pdf_reader.py
# SonuAI — PDF reader + lightweight RAG (extract, chunk, Gemini QA)

import re
import sys
from pathlib import Path

try:
    from pypdf import PdfReader
    _PYPdf = True
except ImportError:
    try:
        from PyPDF2 import PdfReader
        _PYPdf = True
    except ImportError:
        _PYPdf = False


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


CONFIG_PATH = get_config_path('api_keys.json')

_SEARCH_DIRS = [
    Path.home() / "Documents",
    Path.home() / "Downloads",
    Path.home() / "Desktop",
    Path.home(),
]

MODEL = "gemini-3.8-flash"
CHUNK_SIZE = 2600
TOP_CHUNKS = 3


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _resolve_pdf(raw: str) -> Path | None:
    """Accept an absolute path, a path relative to base dir, or a bare file name."""
    raw = (raw or "").strip().strip('"')
    if not raw:
        return None

    cand = Path(raw)
    if cand.is_absolute() and cand.exists():
        return cand
    if not cand.suffix:
        cand = cand.with_suffix(".pdf")

    if cand.exists():
        return cand

    for d in _SEARCH_DIRS:
        p = d / cand.name
        if p.exists():
            return p
        if Path.home() in [d]:
            for sub in ("Documents", "Downloads", "Desktop"):
                q = d / sub / cand.name
                if q.exists():
                    return q
    return None


def extract_pages(path: str | Path) -> list[dict[str, int | str]]:
    """Extract local PDF text one page at a time with stable 1-based page numbers.

    This function performs text extraction only; it does not run OCR or send the
    document to a cloud provider. Individual page extraction errors are exposed
    in the returned ``error`` field instead of being mistaken for page text.
    """
    if not _PYPdf:
        raise RuntimeError("pypdf is not installed. Run: pip install pypdf")

    reader = PdfReader(str(Path(path)))
    extracted: list[dict[str, int | str]] = []
    for page_number, page in enumerate(reader.pages, start=1):
        error = ""
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            text = ""
            error = str(exc)[:240]
        extracted.append({"page_number": page_number, "text": text, "error": error})
    return extracted


def extract_text(path: str | Path) -> str:
    """Return extractable PDF text with page labels suitable for citations."""
    blocks = []
    for page in extract_pages(path):
        text = str(page["text"]).strip()
        if text:
            blocks.append(f"[PAGE {page['page_number']}]\n{text}")
    return "\n\n".join(blocks)


def _extract_text(path: Path) -> str:
    """Legacy flattened-text helper used by the existing read/QA commands."""
    return "\n\n".join(
        str(page["text"]).strip()
        for page in extract_pages(path)
        if str(page["text"]).strip()
    )


def _chunk_text(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    return [text[i:i + CHUNK_SIZE] for i in range(0, len(text), CHUNK_SIZE)]


def _pick_chunks(question: str, chunks: list[str]) -> list[str]:
    words = {w for w in re.findall(r"\w{3,}", question.lower()) if w not in
             {"the", "and", "for", "with", "from", "that", "this", "what",
              "where", "when", "which", "how", "about", "are", "was", "pdf",
              "file", "tell", "does", "did"}}
    scored = []
    for i, chunk in enumerate(chunks):
        low = chunk.lower()
        score = sum(1 for w in words if w in low)
        scored.append((score, i, chunk))
    scored.sort(key=lambda t: t[0], reverse=True)
    picked = [t[2] for t in scored if t[0] > 0][:TOP_CHUNKS]
    if not picked:
        picked = chunks[:1]
    return picked


def _ask_gemini(question: str, context: str) -> str:
    from google import genai
    client = genai.Client(api_key=_get_api_key())
    prompt = (
        "You are SonuAI. Answer the user's question using ONLY the document "
        "excerpt below. Be accurate and concise (max 4 sentences). If the answer "
        "is not in the excerpt, say you couldn't find it in the document.\n\n"
        f"DOCUMENT EXCERPT:\n{context}\n\n"
        f"QUESTION: {question}"
    )
    try:
        resp = client.models.generate_content(model=MODEL, contents=prompt)
        return (resp.text or "").strip() or "No answer, sir."
    except Exception as e:
        if "flash" in MODEL or "429" in str(e):
            try:
                resp = client.models.generate_content(
                    model="gemini-3.5-flash-lite", contents=prompt)
                return (resp.text or "").strip() or "No answer, sir."
            except Exception:
                pass
        return f"PDF question failed: {e}"


def read_pdf(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Extract and summarize a PDF file."""
    params = parameters or {}
    path   = _resolve_pdf(str(params.get("path", params.get("file", ""))))
    if path is None:
        return ("I couldn't find that PDF, sir. Give me the file name or a path "
                "(e.g. 'manual.pdf' or 'C:\\Users\\you\\Documents\\manual.pdf').")

    try:
        text = _extract_text(path)
    except Exception as e:
        return f"Could not read the PDF: {e}"

    if not text.strip():
        return f"'{path.name}' is a scanned PDF with no extractable text, sir."

    pages = len(PdfReader(str(path)).pages)
    preview = text[:1200] + ("…" if len(text) > 1200 else "")
    return (
        f"'{path.name}' — {pages} pages, about {len(text)} characters.\n\n"
        f"Preview:\n{preview}"
    )


def pdf_qa(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Answer a question about a PDF's contents (lightweight RAG)."""
    params   = parameters or {}
    path     = _resolve_pdf(str(params.get("path", params.get("file", ""))))
    question = str(params.get("question", params.get("query", ""))).strip()

    if path is None:
        return ("I couldn't find that PDF, sir. Give me the file name or a path.")
    if not question:
        return "What would you like to know from the document, sir?"

    try:
        text = _extract_text(path)
    except Exception as e:
        return f"Could not read the PDF: {e}"

    chunks = _chunk_text(text)
    if not chunks:
        return f"'{path.name}' has no extractable text, sir."
    picked = _pick_chunks(question, chunks)
    return _ask_gemini(question, "\n\n---\n\n".join(picked))
