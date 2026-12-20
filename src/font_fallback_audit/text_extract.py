"""HTML and plain-text visible character extraction without a headless browser."""

from __future__ import annotations

import unicodedata
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from .models import ExtractedText, InvalidAuditInputError

_IGNORED_HTML_TAGS = frozenset({"script", "style", "noscript", "template"})


class _VisibleHtmlTextParser(HTMLParser):
    """Collect visible text nodes from HTML while ignoring script/style subtrees."""

    def __init__(self) -> None:
        """Initialize parser state with empty visible buffer and ignored tag depth."""
        super().__init__(convert_charrefs=True)
        self._ignore_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Track entry into non-rendered HTML elements such as `<script>` and `<style>`.

        Args:
            tag: Lowercase or raw HTML tag name.
            attrs: Attribute key-value pairs (unused).
        """
        if tag.casefold() in _IGNORED_HTML_TAGS:
            self._ignore_depth += 1

    def handle_endtag(self, tag: str) -> None:
        """Track exit from non-rendered HTML elements.

        Args:
            tag: HTML closing tag name.
        """
        if tag.casefold() in _IGNORED_HTML_TAGS and self._ignore_depth > 0:
            self._ignore_depth -= 1

    def handle_data(self, data: str) -> None:
        """Capture visible character data outside ignored containers.

        Args:
            data: Unescaped HTML text node fragment.
        """
        if self._ignore_depth == 0 and data:
            self._chunks.append(data)

    @property
    def visible_text(self) -> str:
        """Return joined visible text extracted from the parsed HTML."""
        return " ".join(self._chunks)


class TextExtractor:
    """Extract visible non-whitespace character inventories from HTML, text files, or strings."""

    def extract_from_html(self, path: Path) -> ExtractedText:
        """Read a UTF-8 HTML file and extract visible rendered characters.

        Args:
            path: Filesystem path to an `.html` or `.htm` document.

        Returns:
            `ExtractedText` containing character occurrence counts.

        Raises:
            InvalidAuditInputError: If the path cannot be read, is invalid UTF-8,
                or yields no visible non-whitespace characters.
        """
        raw_html = self._read_utf8_file(path, kind="HTML")
        parser = _VisibleHtmlTextParser()
        parser.feed(raw_html)
        parser.close()
        return self._build_extracted(parser.visible_text, source=str(path))

    def extract_from_text_file(self, path: Path) -> ExtractedText:
        """Read a UTF-8 plain-text or Markdown file and count visible characters.

        Args:
            path: Filesystem path to a UTF-8 text file.

        Returns:
            `ExtractedText` containing visible character counts.

        Raises:
            InvalidAuditInputError: If the file is missing, unreadable, invalid UTF-8,
                or has no visible characters.
        """
        raw_text = self._read_utf8_file(path, kind="text")
        return self._build_extracted(raw_text, source=str(path))

    def extract_from_string(self, text: str, source_label: str = "<inline-text>") -> ExtractedText:
        """Count visible characters from an inline CLI or API string.

        Args:
            text: Input Unicode text string.
            source_label: Display label stored on the returned `ExtractedText`.

        Returns:
            `ExtractedText` containing visible character counts.

        Raises:
            InvalidAuditInputError: If `text` contains no visible non-whitespace characters.
        """
        return self._build_extracted(text, source=source_label)

    @staticmethod
    def _read_utf8_file(path: Path, *, kind: str) -> str:
        """Safely read a regular UTF-8 file from disk.

        Args:
            path: File path to read.
            kind: Human-readable label (`"HTML"` or `"text"`).

        Returns:
            Decoded UTF-8 file contents.

        Raises:
            InvalidAuditInputError: If file does not exist, is not a file, or fails UTF-8 decoding.
        """
        try:
            if not path.exists():
                raise InvalidAuditInputError(f"Input {kind} file not found: {path}")
            if not path.is_file():
                raise InvalidAuditInputError(f"Input {kind} path is not a regular file: {path}")
            return path.read_text(encoding="utf-8")
        except InvalidAuditInputError:
            raise
        except (OSError, UnicodeDecodeError) as exc:
            raise InvalidAuditInputError(f"Cannot read UTF-8 {kind} file {path}: {exc}") from exc

    @staticmethod
    def _build_extracted(raw_text: str, *, source: str) -> ExtractedText:
        """Filter whitespace/control codepoints and aggregate visible character counts.

        Args:
            raw_text: Visible text payload.
            source: Display label or file path.

        Returns:
            `ExtractedText` instance.

        Raises:
            InvalidAuditInputError: If zero visible characters remain after filtering.
        """
        counts: Counter[str] = Counter()
        for ch in raw_text:
            if ch.isspace():
                continue
            if unicodedata.category(ch) in {"Cc", "Cf", "Cs"}:
                continue
            counts[ch] += 1

        if not counts:
            raise InvalidAuditInputError(
                f"No visible non-whitespace characters found in input: {source}"
            )
        return ExtractedText(source=source, char_counts=dict(counts), raw_text=raw_text.strip())
