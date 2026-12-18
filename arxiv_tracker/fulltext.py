"""Download an entire arXiv PDF and extract every page before summarization."""
from hashlib import sha256
from io import BytesIO
import re
from tempfile import TemporaryFile

from pypdf import PdfReader
import requests

from .client import HEADERS, _wait_for_arxiv
import logging

logger = logging.getLogger(__name__)


class FullTextError(RuntimeError):
    def __init__(self, message, *, permanent=False):
        super().__init__(message)
        self.permanent = bool(permanent)


def _pdf_url(item):
    # Use the versioned arXiv ID returned by the feed, never a page's arbitrary links.
    identifier = re.sub(r"^https?://(?:export\.)?arxiv\.org/abs/", "", item.get("id") or "")
    if not re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-zA-Z.-]+/\d{7})(?:v\d+)?", identifier):
        raise FullTextError("Missing or invalid arXiv ID for full-text retrieval")
    return f"https://arxiv.org/pdf/{identifier}"


def extract_pdf_text(data, *, max_pages=150, max_chars=200000):
    source = BytesIO(data) if isinstance(data, bytes) else data
    source.seek(0)
    signature = source.read(5)
    source.seek(0)
    if signature != b"%PDF-":
        raise FullTextError("Full-text response is not a PDF")
    try:
        reader = PdfReader(source)
        if reader.is_encrypted and not reader.decrypt(""):
            raise FullTextError("Cannot read encrypted PDF", permanent=True)
        page_count = len(reader.pages)
        if not 1 <= page_count <= max_pages:
            raise FullTextError(
                f"PDF has {page_count} pages; limit is {max_pages}; no pages were truncated",
                permanent=True,
            )
        pages, text_pages = [], 0
        for index, page in enumerate(reader.pages, 1):
            text = (page.extract_text(extraction_mode="layout") or "").strip()
            text_pages += bool(text)
            pages.append(f"[Page {index}]\n{text or '[No extractable text on this page]'}")
        text = "\n\n".join(pages)
        if sum(len(value) for value in pages) < 1500 or text_pages < max(1, page_count * 0.75):
            raise FullTextError(
                "PDF has too little extractable text; cannot produce a full-paper report",
                permanent=True,
            )
        if len(text) > max_chars:
            raise FullTextError(
                f"Full text exceeds {max_chars} characters; increase the limit instead of truncating",
                permanent=True,
            )
        return text, page_count, text_pages
    except FullTextError:
        raise
    except Exception as exc:
        raise FullTextError(f"PDF parsing failed: {exc}", permanent=True) from exc


def load_paper_fulltext(item, config=None, *, figure_config=None, figure_dir=None):
    config = config or {}
    url = _pdf_url(item)
    limit = int(config.get("max_bytes", 128 * 1024 * 1024))
    timeout = int(config.get("timeout", 60))
    try:
        _wait_for_arxiv()
        # Keep large PDF bytes on disk instead of assembling several copies in RAM.
        digest, received = sha256(), 0
        with TemporaryFile(mode="w+b") as pdf:
            with requests.get(url, headers=HEADERS, timeout=(10, timeout), stream=True) as response:
                response.raise_for_status()
                size = response.headers.get("Content-Length")
                if size and int(size) > limit:
                    raise FullTextError(
                        f"Full PDF is {int(size) / 1048576:.1f} MiB; download limit is "
                        f"{limit / 1048576:.1f} MiB ({limit} bytes). Increase fulltext.max_bytes.",
                        permanent=True,
                    )
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    received += len(chunk)
                    if received > limit:
                        raise FullTextError(
                            f"Full PDF exceeds download limit ({limit} bytes). Increase fulltext.max_bytes.",
                            permanent=True,
                        )
                    pdf.write(chunk)
                    digest.update(chunk)
            text, pages, text_pages = extract_pdf_text(
                pdf, max_pages=int(config.get("max_pages", 150)),
                max_chars=int(config.get("max_chars", 200000)),
            )
            if figure_config and figure_config.get("enabled") and figure_dir:
                try:
                    from .figures import extract_framework_figure
                    figure = extract_framework_figure(pdf, text, pdf_url=url, output_dir=figure_dir, config=figure_config)
                    item["figures"] = [figure] if figure else []
                    item["figure_status"] = "found" if figure else "not_found"
                    if figure:
                        item["_figure_dir"] = str(figure_dir)
                except Exception as exc:
                    logger.warning("[Figure] Could not extract original figure for %s: %s", item.get("id"), exc)
                    item["figures"], item["figure_status"] = [], "error"
        return text, {"url": url, "format": "pdf", "pages": pages, "text_pages": text_pages,
                      "characters": len(text), "bytes": received, "sha256": digest.hexdigest()}
    except FullTextError:
        raise
    except Exception as exc:
        raise FullTextError(f"Full-text retrieval failed for {item.get('id')}: {exc}") from exc
