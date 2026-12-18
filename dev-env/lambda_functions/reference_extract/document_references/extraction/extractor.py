from citeurl import Citator


class ReferenceExtractor:
    """Extract citation occurrences using CiteURL."""

    def __init__(self) -> None:
        self._citator = Citator()

    def extract(self, text: str) -> list:
        """Return citations in their original order."""
        return self._citator.list_cites(text)
