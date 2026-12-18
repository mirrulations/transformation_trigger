import re
from array import array
from dataclasses import dataclass


@dataclass(frozen=True)
class NormalizedText:
    source: str
    text: str
    start_offsets: array
    end_offsets: array

    def source_span(self, start: int, end: int) -> tuple[int, int]:
        """Map a normalized span to the original source."""
        if not 0 <= start < end <= len(self.text):
            raise ValueError("Invalid span in normalized text.")

        return self.start_offsets[start], self.end_offsets[end - 1]


def normalize_whitespace(source: str) -> NormalizedText:
    """Collapse whitespace while preserving source positions."""
    parts = []
    starts = array("Q")
    ends = array("Q")

    for match in re.finditer(r"\s+|\S+", source):
        chunk = match.group()

        if chunk.isspace():
            parts.append(" ")
            starts.append(match.start())
            ends.append(match.end())
        else:
            parts.append(chunk)
            starts.extend(range(match.start(), match.end()))
            ends.extend(range(match.start() + 1, match.end() + 1))

    return NormalizedText(
        source=source,
        text="".join(parts),
        start_offsets=starts,
        end_offsets=ends,
    )
