import re
from bisect import bisect_right

from citeurl.citation import Citation

from document_references.extraction.preprocessing import NormalizedText


def citations_to_records(
    citations: list[Citation],
    prepared: NormalizedText,
) -> list[dict]:
    """Convert citations into records with original source locations."""
    source = prepared.source

    line_starts = [0]
    line_starts.extend(
        match.end()
        for match in re.finditer(r"\r\n|\r|\n", source)
    )

    records = []

    for citation in citations:
        start, end = prepared.source_span(*citation.span)

        records.append({
            "original": source[start:end],
            "matched": citation.text,
            "canonical": citation.name,
            "citation_type": citation.template.name,
            "url": citation.URL,
            "location": _span_to_location(start, end, line_starts),
        })

    return records


def _span_to_location(
    start: int,
    end: int,
    line_starts: list[int],
) -> dict[str, int]:
    """Return one-based positions, including the final character."""
    start_row = bisect_right(line_starts, start) - 1
    end_row = bisect_right(line_starts, end - 1) - 1

    return {
        "start_line": start_row + 1,
        "start_column": start - line_starts[start_row] + 1,
        "end_line": end_row + 1,
        "end_column": end - line_starts[end_row],
    }
