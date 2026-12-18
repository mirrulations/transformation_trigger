from pathlib import Path

from document_references.document_io import read_html
from document_references.extraction.extractor import ReferenceExtractor
from document_references.extraction.preprocessing import normalize_whitespace
from document_references.extraction.serialization import citations_to_records


def document_id_from_html(path: Path) -> str:
    """Get the document ID from an HTML filename."""
    return path.stem.removesuffix("_content")


def build_references(
    html_path: Path,
    extractor: ReferenceExtractor,
) -> dict:
    """Extract references without depending on document metadata."""
    source = read_html(html_path)
    prepared = normalize_whitespace(source)
    citations = extractor.extract(prepared.text)

    return {
        "document_id": document_id_from_html(html_path),
        "references": citations_to_records(citations, prepared),
    }
