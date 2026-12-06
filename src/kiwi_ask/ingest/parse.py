"""Parse PDFs with Document Intelligence `prebuilt-layout` (markdown) and cache the result.

The resource is S0, billed per page, so each result is cached under
`data/parsed/<agency>/<stem>.json` and reused until the PDF changes or `--reparse`.
"""

import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import DocumentContentFormat

from kiwi_ask.common.azure import get_credential
from kiwi_ask.common.config import get_settings
from kiwi_ask.ingest.sources import Source

log = logging.getLogger(__name__)

MODEL_ID = "prebuilt-layout"


@dataclass(frozen=True)
class ParsedDoc:
    content: str  # markdown
    page_count: int
    file_sha256: str
    model_id: str


def truncation_warning(page_counts: list[int]) -> str | None:
    """Warn when more than half the documents have exactly 2 pages.

    The F0 tier analyses only the first 2 pages of each PDF. A few real 2-page
    documents are normal, so one 2-page document alone is not a warning.
    """
    two = sum(1 for n in page_counts if n == 2)
    if two * 2 <= len(page_counts):
        return None
    return (
        f"{two} of {len(page_counts)} documents have exactly 2 pages: Document "
        "Intelligence may be on F0, which only analyses the first 2 pages. Check the "
        "tier, then run with --reparse."
    )


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cache_path(parsed_dir: Path, source: Source) -> Path:
    return parsed_dir / source.agency / f"{source.stem}.json"


def load_cache(path: Path) -> ParsedDoc | None:
    if not path.exists():
        return None
    return ParsedDoc(**json.loads(path.read_text(encoding="utf-8")))


def save_cache(path: Path, doc: ParsedDoc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(doc), ensure_ascii=False), encoding="utf-8")


def get_docintel_client() -> DocumentIntelligenceClient:
    endpoint = get_settings().docintel_endpoint
    if not endpoint:
        raise RuntimeError("Missing environment variable DOCINTEL_ENDPOINT.")
    return DocumentIntelligenceClient(endpoint=endpoint, credential=get_credential())


def parse_pdf(client: DocumentIntelligenceClient, pdf: Path, sha256: str) -> ParsedDoc:
    """One Document Intelligence call, billed per PDF page (S0)."""
    start = time.perf_counter()
    with pdf.open("rb") as f:
        poller = client.begin_analyze_document(
            MODEL_ID, f, output_content_format=DocumentContentFormat.MARKDOWN
        )
        result = poller.result()
    pages = len(result.pages or [])
    log.info(
        "parsed %s: %d pages in %.1fs", pdf.name, pages, time.perf_counter() - start
    )
    return ParsedDoc(
        content=result.content,
        page_count=pages,
        file_sha256=sha256,
        model_id=result.model_id,
    )
