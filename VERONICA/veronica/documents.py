"""Document ingestion and text extraction for VERONICA.

Extraction is dependency-aware: each format uses whatever local library is
actually installed. When a format cannot be read, the real reason is returned
instead of a fabricated result.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from . import config

ALLOWED_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".log", ".yaml", ".yml",
    ".pdf", ".docx", ".html", ".htm", ".py", ".js", ".ts", ".css", ".sql", ".rtf",
}

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".log", ".yaml", ".yml",
    ".html", ".htm", ".py", ".js", ".ts", ".css", ".sql", ".rtf",
}

MAX_CHARS_FOR_CONTEXT = 12000


class ExtractionError(RuntimeError):
    pass


def validate(filename: str, size_bytes: int) -> str:
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ExtractionError(
            f"Unsupported file type '{extension or 'unknown'}'. Supported: "
            + ", ".join(sorted(ALLOWED_EXTENSIONS))
        )
    if size_bytes > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise ExtractionError(
            f"File is larger than the {config.MAX_UPLOAD_MB} MB limit."
        )
    if size_bytes == 0:
        raise ExtractionError("The uploaded file is empty.")
    return extension


def _pdf_text(path: Path) -> str:
    errors = []
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "") for page in reader.pages]
        return "\n\n".join(p.strip() for p in pages if p.strip())
    except ImportError:
        errors.append("pypdf not installed")
    except Exception as exc:
        errors.append(f"pypdf failed: {exc}")

    try:
        from PyPDF2 import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        return "\n\n".join(
            (page.extract_text() or "").strip() for page in reader.pages
        ).strip()
    except ImportError:
        errors.append("PyPDF2 not installed")
    except Exception as exc:
        errors.append(f"PyPDF2 failed: {exc}")

    try:
        from pdfminer.high_level import extract_text  # type: ignore

        return extract_text(str(path)).strip()
    except ImportError:
        errors.append("pdfminer.six not installed")
    except Exception as exc:
        errors.append(f"pdfminer failed: {exc}")

    raise ExtractionError(
        "No PDF text extractor is available or the PDF is image-only. "
        "Install one with: pip install pypdf. Details: " + "; ".join(errors)
    )


def _docx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ExtractionError(f"Not a readable .docx file: {exc}") from exc
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ExtractionError(f"Corrupt document XML: {exc}") from exc
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for paragraph in root.iter(f"{ns}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{ns}t"))
        if text.strip():
            paragraphs.append(text.strip())
    return "\n".join(paragraphs)


def _decode_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def extract_text(path: Path, extension: str) -> str:
    if extension == ".pdf":
        text = _pdf_text(path)
    elif extension == ".docx":
        text = _docx_text(path)
    elif extension in TEXT_EXTENSIONS:
        text = _decode_text(path)
        if extension in (".html", ".htm"):
            text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", text, flags=re.I)
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"\s+", " ", text)
    else:
        raise ExtractionError(f"No extractor for {extension}")

    text = text.replace("\x00", " ").strip()
    if not text:
        raise ExtractionError(
            "No text could be extracted. The file may be image-only or empty."
        )
    return text


def context_for_model(text: str, question: str | None = None) -> str:
    """Trim document text to a context window, optionally focusing on a question."""
    if len(text) <= MAX_CHARS_FOR_CONTEXT:
        return text
    if question:
        words = [w for w in re.findall(r"\w{4,}", question.lower())][:8]
        best_start, best_score = 0, -1
        window = MAX_CHARS_FOR_CONTEXT
        step = window // 2
        lowered = text.lower()
        for start in range(0, max(1, len(text) - window), step):
            chunk = lowered[start:start + window]
            score = sum(chunk.count(word) for word in words)
            if score > best_score:
                best_score, best_start = score, start
        return text[best_start:best_start + MAX_CHARS_FOR_CONTEXT]
    return text[:MAX_CHARS_FOR_CONTEXT]
