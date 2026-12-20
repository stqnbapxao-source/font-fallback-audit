"""Local SFNT/WOFF/WOFF2 binary font inspector using `fontTools` and `brotli`."""

from __future__ import annotations

import struct
from io import BytesIO
from pathlib import Path
from typing import Any

import brotli
from fontTools.ttLib import TTFont, TTLibError

from .models import FontMetadata, FontReadError

_MAX_FONT_BYTES = 50 * 1024 * 1024


class FontInspector:
    """Read local `.ttf`, `.otf`, `.woff`, and `.woff2` binaries and inspect `cmap` coverage."""

    def inspect_file(self, path: Path) -> FontMetadata:
        """Inspect a local font binary file on disk.

        Args:
            path: Filesystem path to a `.ttf`, `.otf`, `.woff`, or `.woff2` font file.

        Returns:
            Immutable `FontMetadata` with full Unicode codepoint coverage.

        Raises:
            FontReadError: If the path is missing, unreadable, too large, malformed,
                or lacks a usable Unicode `cmap` subtable.
        """
        try:
            if not path.exists():
                raise FontReadError(f"Font file not found: {path}")
            if not path.is_file():
                raise FontReadError(f"Font path is not a regular file: {path}")
            size = path.stat().st_size
            if size <= 0:
                raise FontReadError(f"Font file is empty: {path}")
            if size > _MAX_FONT_BYTES:
                raise FontReadError(f"Font file exceeds 50 MB limit: {path}")
            raw_bytes = path.read_bytes()
        except FontReadError:
            raise
        except OSError as exc:
            raise FontReadError(f"Cannot read font file {path}: {exc}") from exc

        return self.inspect_bytes(raw_bytes, source_label=str(path))

    def inspect_bytes(self, data: bytes, source_label: str = "<bytes>") -> FontMetadata:
        """Inspect raw font binary bytes in memory (supporting data URIs and files).

        Args:
            data: Raw SFNT, WOFF, or WOFF2 binary payload.
            source_label: Display label stored on the returned metadata.

        Returns:
            Immutable `FontMetadata` with extracted `cmap` coverage and OpenType flags.

        Raises:
            FontReadError: If `data` is empty, exceeds limits, cannot be decoded as a font,
                or lacks a Unicode `cmap` table.
        """
        if not data:
            raise FontReadError(f"Font payload is empty: {source_label}")
        if len(data) > _MAX_FONT_BYTES:
            raise FontReadError(f"Font payload exceeds 50 MB limit: {source_label}")

        try:
            with TTFont(BytesIO(data), lazy=True) as tt:
                return self._extract_metadata(tt, source_label)
        except FontReadError:
            raise
        except (TTLibError, OSError, EOFError, ValueError, KeyError, struct.error, brotli.error) as exc:
            raise FontReadError(f"Failed to parse font binary {source_label}: {exc}") from exc

    def _extract_metadata(self, tt: TTFont, source_label: str) -> FontMetadata:
        """Extract `cmap` codepoints and metadata from an open `TTFont`.

        Args:
            tt: Open `fontTools.ttLib.TTFont` instance.
            source_label: Source filename or label.

        Returns:
            Populated `FontMetadata` instance.

        Raises:
            FontReadError: If no Unicode `cmap` subtable maps any characters.
        """
        cmap = tt.getBestCmap()
        if not cmap:
            raise FontReadError(f"Font contains no usable Unicode cmap subtable: {source_label}")

        codepoints = frozenset(int(cp) for cp in cmap if 0 <= int(cp) <= 0x10FFFF)
        if not codepoints:
            raise FontReadError(f"Font Unicode cmap is empty: {source_label}")

        family_name = (
            self._read_name(tt, 16)
            or self._read_name(tt, 1)
            or Path(source_label).stem
        )
        subfamily_name = self._read_name(tt, 17) or self._read_name(tt, 2) or "Regular"
        postscript_name = self._read_name(tt, 6) or ""
        font_format = self._detect_format(tt)
        weight_class, is_italic = self._read_style_metrics(tt)
        glyph_count = len(tt.getGlyphOrder())

        return FontMetadata(
            source=source_label,
            family_name=family_name,
            subfamily_name=subfamily_name,
            postscript_name=postscript_name,
            font_format=font_format,
            weight_class=weight_class,
            is_italic=is_italic,
            glyph_count=glyph_count,
            cmap_count=len(codepoints),
            has_gpos="GPOS" in tt,
            has_gsub="GSUB" in tt,
            codepoints=codepoints,
        )

    @staticmethod
    def _detect_format(tt: TTFont) -> str:
        """Infer container or outline format from the parsed `TTFont`.

        Args:
            tt: Open `TTFont` object.

        Returns:
            One of `"woff2"`, `"woff"`, `"otf"`, or `"ttf"`.
        """
        if tt.flavor == "woff2":
            return "woff2"
        if tt.flavor == "woff":
            return "woff"
        if "CFF " in tt or "CFF2" in tt:
            return "otf"
        return "ttf"

    @staticmethod
    def _read_name(tt: TTFont, name_id: int) -> str:
        """Safely read a string entry from the OpenType `name` table.

        Args:
            tt: Open `TTFont` object.
            name_id: OpenType `nameID` integer.

        Returns:
            Trimmed decoded string, or empty string if missing or undecodable.
        """
        if "name" not in tt:
            return ""
        try:
            name_table: Any = tt["name"]
            value = name_table.getDebugName(name_id)
            return value.strip() if isinstance(value, str) else ""
        except (TTLibError, UnicodeError, KeyError, AttributeError):
            return ""

    @staticmethod
    def _read_style_metrics(tt: TTFont) -> tuple[int, bool]:
        """Extract numeric weight class and italic flag from `OS/2` and `head`.

        Args:
            tt: Open `TTFont` object.

        Returns:
            Tuple of `(weight_class, is_italic)`.
        """
        weight_class = 400
        is_italic = False
        try:
            if "OS/2" in tt:
                os2: Any = tt["OS/2"]
                weight_class = int(getattr(os2, "usWeightClass", 400) or 400)
                is_italic = bool(int(getattr(os2, "fsSelection", 0)) & 0x01)
            if not is_italic and "head" in tt:
                head: Any = tt["head"]
                is_italic = bool(int(getattr(head, "macStyle", 0)) & 0x02)
        except (TTLibError, TypeError, ValueError, KeyError):
            pass
        return weight_class, is_italic
