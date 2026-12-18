import warnings
from pathlib import Path


def read_html(path: Path) -> str:
    """Read HTML while preserving source characters and line endings."""
    if path.suffix.lower() not in {".html", ".htm"}:
        raise ValueError(f"Expected an HTML file: {path}")

    raw = path.read_bytes()

    try:
        return raw.decode("utf-8")

    except UnicodeDecodeError:
        non_ascii_bytes = {value for value in raw if value >= 128}

        # Known legacy Federal Register files contain ASCII plus 0xA4.
        if non_ascii_bytes != {0xA4}:
            raise

        warnings.warn(
            f"Reading legacy HTML as Latin-1: {path}",
            UnicodeWarning,
            stacklevel=2,
        )
        return raw.decode("latin-1")
