"""Local-only, page-aware intake and retrieval for Project Studio references.

The ingestor extracts text and computes hashes without OCR, downloads, provider
calls, or mutation of source files. Returned chunks keep stable 1-based PDF
page citations so downstream code can distinguish evidence from policy.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Iterable

MAX_REFERENCE_BYTES = 64 * 1024 * 1024
MAX_REFERENCE_TEXT_CHARS = 2 * 1024 * 1024
DEFAULT_CHUNK_CHARS = 1800
DEFAULT_CHUNK_OVERLAP = 180

_WORD_RE = re.compile(r"[\w\u0980-\u09ff\u0900-\u097f]{2,}", re.UNICODE)
_STOP_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "what", "when",
    "where", "which", "how", "about", "into", "your", "you", "are", "was",
    "were", "will", "would", "should", "can", "could", "have", "has", "had",
    "একটি", "এবং", "করে", "জন্য", "থেকে", "করা", "হবে", "কী", "কেন",
    "একটা", "यह", "और", "है", "का", "की", "के", "लिए", "क्या", "कैसे",
}
_TEXT_EXTENSIONS = {
    ".txt", ".md", ".rst", ".csv", ".json", ".yaml", ".yml", ".toml",
    ".ini", ".xml", ".html", ".htm", ".css", ".js", ".ts", ".py",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _split_page(text: str, *, chunk_chars: int, overlap: int) -> list[str]:
    clean = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not clean:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_chars)
        if end < len(clean):
            floor = start + max(1, chunk_chars // 2)
            cut = max(
                clean.rfind("\n\n", floor, end),
                clean.rfind("\n", floor, end),
                clean.rfind(". ", floor, end),
                clean.rfind("; ", floor, end),
                clean.rfind(" ", floor, end),
            )
            if cut > start:
                end = cut + 1
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(clean):
            break
        next_start = max(start + 1, end - overlap)
        start = next_start
    return chunks


def ingest_reference(
    path: str | Path,
    *,
    chunk_chars: int = DEFAULT_CHUNK_CHARS,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
    max_bytes: int = MAX_REFERENCE_BYTES,
) -> dict[str, Any]:
    """Extract one supported reference locally and return metadata + chunks.

    Status values include ``ready``, ``no_extractable_text``, ``unsupported``,
    ``missing``, ``oversized``, and ``extraction_error``. No OCR fallback is
    attempted for scanned PDFs.
    """
    source = Path(path).expanduser()
    record: dict[str, Any] = {
        "path": str(source),
        "filename": source.name,
        "sha256": "",
        "size_bytes": 0,
        "page_count": None,
        "status": "missing",
        "errors": [],
        "chunks": [],
    }
    if not source.is_file():
        return record
    if chunk_chars < 128 or overlap < 0 or overlap >= chunk_chars:
        raise ValueError("chunk_chars must be >= 128 and overlap must be smaller")
    try:
        size = source.stat().st_size
        record["size_bytes"] = int(size)
        if size > max_bytes:
            record["status"] = "oversized"
            record["errors"] = [f"File exceeds local reference limit ({max_bytes} bytes)."]
            return record
        record["sha256"] = _sha256(source)
        ext = source.suffix.lower()
        pages: list[tuple[int | None, str]] = []
        if ext == ".pdf":
            from actions.pdf_reader import extract_pages
            page_records = extract_pages(source)
            record["page_count"] = len(page_records)
            for page in page_records:
                number = int(page.get("page_number") or 0)
                text = str(page.get("text") or "")
                if page.get("error"):
                    record["errors"].append({
                        "page_number": number,
                        "error": str(page.get("error") or "")[:240],
                    })
                if text.strip():
                    pages.append((number, text))
        elif ext == ".docx":
            import docx
            document = docx.Document(str(source))
            text = "\n".join(paragraph.text for paragraph in document.paragraphs if paragraph.text.strip())
            pages = [(None, text)] if text.strip() else []
        elif ext in _TEXT_EXTENSIONS:
            text = source.read_text(encoding="utf-8", errors="replace")
            if len(text) > MAX_REFERENCE_TEXT_CHARS:
                record["status"] = "oversized"
                record["errors"] = ["Extracted text exceeds the local reference text limit."]
                return record
            pages = [(None, text)] if text.strip() else []
        else:
            record["status"] = "unsupported"
            record["errors"] = [f"No local text extractor is registered for {ext or 'this file type' }."]
            return record

        chunks: list[dict[str, Any]] = []
        for page_number, page_text in pages:
            page_chunks = _split_page(page_text, chunk_chars=chunk_chars, overlap=overlap)
            for index, text in enumerate(page_chunks, start=1):
                chunks.append({
                    "source_path": str(source),
                    "filename": source.name,
                    "sha256": record["sha256"],
                    "page_number": page_number,
                    "chunk_index": index,
                    "text": text,
                })
        record["chunks"] = chunks
        if chunks:
            record["status"] = "ready"
        elif ext == ".pdf":
            record["status"] = "no_extractable_text"
            record["errors"].append(
                "No extractable text was found; OCR/cloud processing was not started."
            )
        else:
            record["status"] = "no_extractable_text"
            record["errors"].append("No extractable text was found.")
        return record
    except Exception as exc:
        record["status"] = "extraction_error"
        record["errors"] = [f"{type(exc).__name__}: {str(exc)[:240]}"]
        return record


def _terms(text: str) -> set[str]:
    return {
        word.lower()
        for word in _WORD_RE.findall(str(text or "").lower())
        if word.lower() not in _STOP_WORDS
    }


def _chunk_score(query: str, chunk: dict[str, Any]) -> int:
    query_terms = _terms(query)
    if not query_terms:
        return 0
    text = str(chunk.get("text") or "").lower()
    chunk_terms = set(_WORD_RE.findall(text))
    score = len(query_terms & chunk_terms)
    for phrase in sorted((q for q in query_terms if len(q) > 5), key=len, reverse=True):
        if phrase in text:
            score += 2
    return score


def retrieve_chunks(
    query: str,
    chunks: Iterable[dict[str, Any]],
    *,
    max_chunks: int = 10,
    max_context_chars: int = 14_000,
    include_page_edges: bool = True,
) -> list[dict[str, Any]]:
    """Rank chunks for a query, retaining each PDF's first/last evidence page.

    Results are ordered in source/page order for readable citations. Exact
    query terms can retrieve any page in a long document, not just the prefix.
    """
    rows = [dict(chunk) for chunk in chunks if isinstance(chunk, dict) and str(chunk.get("text") or "").strip()]
    if not rows or max_chunks <= 0 or max_context_chars <= 0:
        return []

    ranked = sorted(
        rows,
        key=lambda chunk: (
            -_chunk_score(query, chunk),
            str(chunk.get("source_path") or ""),
            int(chunk.get("page_number") or 0),
            int(chunk.get("chunk_index") or 0),
        ),
    )
    selected: list[dict[str, Any]] = []
    selected_keys: set[tuple[str, int | None, int]] = set()

    def add(chunk: dict[str, Any]) -> None:
        key = (
            str(chunk.get("source_path") or ""),
            chunk.get("page_number"),
            int(chunk.get("chunk_index") or 0),
        )
        if key not in selected_keys and len(selected) < max_chunks:
            selected.append(chunk)
            selected_keys.add(key)

    if include_page_edges:
        by_source: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_source.setdefault(str(row.get("source_path") or row.get("filename") or ""), []).append(row)
        for source_rows in by_source.values():
            source_rows.sort(key=lambda chunk: (
                int(chunk.get("page_number") or 0),
                int(chunk.get("chunk_index") or 0),
            ))
            add(source_rows[0])
            add(source_rows[-1])

    for chunk in ranked:
        if len(selected) >= max_chunks:
            break
        add(chunk)

    # A single huge chunk is prevented by ingest_reference; still honor the
    # context budget for callers supplying arbitrary external chunk records.
    bounded: list[dict[str, Any]] = []
    used = 0
    for chunk in sorted(selected, key=lambda row: (
        str(row.get("source_path") or ""),
        int(row.get("page_number") or 0),
        int(row.get("chunk_index") or 0),
    )):
        text = str(chunk.get("text") or "")
        cost = len(text) + len(str(chunk.get("filename") or "")) + 64
        if used + cost > max_context_chars:
            continue
        bounded.append(chunk)
        used += cost
    return bounded


def format_retrieved_context(chunks: Iterable[dict[str, Any]]) -> str:
    """Format selected evidence with stable filename/page/hash citations."""
    blocks = []
    for chunk in chunks:
        filename = str(chunk.get("filename") or Path(str(chunk.get("source_path") or "reference")).name)
        page = chunk.get("page_number")
        location = f"page {int(page)}" if page is not None else f"chunk {int(chunk.get('chunk_index') or 1)}"
        sha = str(chunk.get("sha256") or "")[:12]
        blocks.append(
            f"[SOURCE: {filename} | {location} | sha256:{sha}]\n{str(chunk.get('text') or '').strip()}"
        )
    return "\n\n".join(blocks)


def retrieve_project_references(
    paths: Iterable[str | Path],
    query: str,
    *,
    max_chunks: int = 12,
    max_context_chars: int = 16_000,
) -> dict[str, Any]:
    """Build a bounded local index and retrieve cited evidence from project inputs."""
    sources = [ingest_reference(path) for path in paths]
    all_chunks = [chunk for source in sources for chunk in source.get("chunks", [])]
    selected = retrieve_chunks(
        query,
        all_chunks,
        max_chunks=max_chunks,
        max_context_chars=max_context_chars,
        include_page_edges=True,
    )
    return {
        "sources": [
            {key: value for key, value in source.items() if key != "chunks"}
            for source in sources
        ],
        "chunks": selected,
        "context": format_retrieved_context(selected),
        "status": "ready" if selected else "no_retrievable_text",
    }
