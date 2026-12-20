"""Domain models, codepoint utilities, and explicit exceptions for font fallback auditing."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from types import MappingProxyType
from typing import Iterable, Mapping

CAUSE_MISSING_IN_FONT = "MISSING_GLYPH_IN_FONT_FILE"
CAUSE_CSS_RANGE_EXCLUSION = "CSS_UNICODE_RANGE_EXCLUSION"
CAUSE_BOTH_RANGE_AND_FONT = "BOTH_RANGE_AND_FONT_MISSING"
CAUSE_CSS_RANGE_REMOTE = "CSS_UNICODE_RANGE_EXCLUDED_REMOTE"
CAUSE_NO_FONT_SOURCE = "NO_INSPECTABLE_FONT_SOURCE"


class FontAuditError(Exception):
    """Base domain exception for all local font fallback audit failures."""


class FontReadError(FontAuditError):
    """Raised when a font binary is missing, unreadable, malformed, or lacks a Unicode cmap."""


class CssParseError(FontAuditError):
    """Raised when a CSS stylesheet cannot be read, lacks `@font-face`, or has invalid syntax."""


class UnknownLocaleError(FontAuditError):
    """Raised when an unsupported locale code is requested.

    Attributes:
        locale: The unrecognized locale tag provided by the caller.
        supported_locales: Tuple of valid built-in locale codes.
    """

    def __init__(self, locale: str, supported_locales: tuple[str, ...]) -> None:
        """Initialize the unknown locale error with supported suggestions.

        Args:
            locale: Unrecognized locale code or tag.
            supported_locales: Sorted tuple of built-in supported locale codes.
        """
        supported = ", ".join(supported_locales)
        super().__init__(f"Unsupported locale {locale!r}; supported locales: {supported}")
        self.locale = locale
        self.supported_locales = supported_locales


class InvalidAuditInputError(FontAuditError):
    """Raised when CLI arguments, text inputs, or output targets are invalid or unsafe."""


def format_codepoint(cp: int) -> str:
    """Format an integer Unicode scalar value in standard `U+XXXX` notation.

    Args:
        cp: Unicode codepoint integer between `0` and `0x10FFFF`.

    Returns:
        Formatted uppercase hex codepoint string such as `U+0103` or `U+1F600`.
    """
    return f"U+{cp:04X}"


def format_codepoint_ranges(codepoints: Iterable[int]) -> tuple[str, ...]:
    """Compress sorted unique codepoints into compact CSS `unicode-range` spans.

    Args:
        codepoints: Iterable of integer Unicode codepoints.

    Returns:
        Tuple of range strings such as `("U+0102-0103", "U+20AB")`.
    """
    ordered = sorted(set(codepoints))
    if not ordered:
        return ()

    ranges: list[str] = []
    start = ordered[0]
    end = ordered[0]
    for cp in ordered[1:]:
        if cp == end + 1:
            end = cp
            continue
        ranges.append(_format_span(start, end))
        start = cp
        end = cp
    ranges.append(_format_span(start, end))
    return tuple(ranges)


def _format_span(start: int, end: int) -> str:
    """Format one inclusive codepoint span.

    Args:
        start: Inclusive start codepoint.
        end: Inclusive end codepoint.

    Returns:
        Single codepoint `U+XXXX` or range `U+XXXX-YYYY`.
    """
    if start == end:
        return format_codepoint(start)
    return f"{format_codepoint(start)}-{end:04X}"


def unicode_char_name(ch: str) -> str:
    """Look up an official Unicode character name with a hex fallback.

    Args:
        ch: Single Unicode character.

    Returns:
        Official Unicode name or `U+XXXX` fallback label.
    """
    return unicodedata.name(ch, format_codepoint(ord(ch)))


@dataclass(frozen=True, slots=True)
class UnicodeRange:
    """Inclusive Unicode scalar range parsed from CSS `unicode-range`.

    Attributes:
        start: Inclusive lower bound (`0..0x10FFFF`).
        end: Inclusive upper bound (`start..0x10FFFF`).
    """

    start: int
    end: int

    def __post_init__(self) -> None:
        """Validate inclusive bounds of the Unicode range.

        Raises:
            CssParseError: If bounds fall outside Unicode scalar range or `start > end`.
        """
        if self.start < 0 or self.end > 0x10FFFF or self.start > self.end:
            raise CssParseError(
                f"Invalid Unicode range bounds: {format_codepoint(self.start)}-{self.end:04X}"
            )

    def contains(self, cp: int) -> bool:
        """Check whether a codepoint lies within this range.

        Args:
            cp: Integer Unicode codepoint.

        Returns:
            True if `start <= cp <= end`.
        """
        return self.start <= cp <= self.end

    def format(self) -> str:
        """Render the range in CSS `unicode-range` notation.

        Returns:
            Range string such as `U+0102-0103` or `U+20AB`.
        """
        return _format_span(self.start, self.end)


@dataclass(frozen=True, slots=True)
class LocaleSpec:
    """Character requirements for an internationalized Latin webfont locale.

    Attributes:
        code: Primary BCP-47 language subtag (e.g. `vi`, `pl`, `tr`).
        name: Human-readable language name.
        diacritics: Non-ASCII diacritics, special letters, and currency glyphs required.
        ascii_required: Core ASCII alphanumeric glyphs required for full-font checks.
        notes: Optional language-specific guidance (e.g. comma-below vs cedilla).
    """

    code: str
    name: str
    diacritics: tuple[str, ...]
    ascii_required: tuple[str, ...]
    notes: str = ""

    @property
    def all_characters(self) -> tuple[str, ...]:
        """Return ASCII and diacritic characters combined in stable order.

        Returns:
            Tuple of unique characters required for full locale coverage.
        """
        seen: set[str] = set()
        ordered: list[str] = []
        for ch in (*self.ascii_required, *self.diacritics):
            if ch not in seen:
                seen.add(ch)
                ordered.append(ch)
        return tuple(ordered)

    def required_characters(self, *, diacritics_only: bool = False) -> tuple[str, ...]:
        """Select either full locale glyphs or non-ASCII diacritics only.

        Args:
            diacritics_only: When True, omit basic ASCII alphanumeric glyphs.

        Returns:
            Tuple of required Unicode characters for this check mode.
        """
        return self.diacritics if diacritics_only else self.all_characters


@dataclass(frozen=True, slots=True)
class FontMetadata:
    """Normalized metadata and Unicode coverage extracted from a local font file.

    Attributes:
        source: Display label or filesystem path of the font binary.
        family_name: Typographic or legacy font family name from `name` table.
        subfamily_name: Subfamily/style label from `name` table.
        postscript_name: PostScript identifier if present.
        font_format: Container/outline format (`ttf`, `otf`, `woff`, or `woff2`).
        weight_class: OS/2 weight class (typically 100..900).
        is_italic: True when italic flag is set in `OS/2` or `head`.
        glyph_count: Total glyph count in `maxp` / glyph order.
        cmap_count: Count of unique Unicode scalar values mapped by best `cmap`.
        has_gpos: Whether an OpenType `GPOS` positioning table is present.
        has_gsub: Whether an OpenType `GSUB` substitution table is present.
        codepoints: Immutable set of mapped Unicode codepoints.
    """

    source: str
    family_name: str
    subfamily_name: str
    postscript_name: str
    font_format: str
    weight_class: int
    is_italic: bool
    glyph_count: int
    cmap_count: int
    has_gpos: bool
    has_gsub: bool
    codepoints: frozenset[int]


@dataclass(frozen=True, slots=True)
class FontFaceRule:
    """Parsed `@font-face` declaration block with optional local binary coverage.

    Attributes:
        index: One-based declaration index in stylesheet order.
        family: Declared `font-family` display name with surrounding quotes removed.
        normalized_family: Case-folded family key used for CSS family matching.
        style: Normalized `font-style` string (default `"normal"`).
        weight: Normalized `font-weight` string (default `"400"`).
        raw_sources: Raw `src` candidate tokens in priority order.
        resolved_source: Chosen font file path, `data:` marker, or remote URL if any.
        source_kind: One of `"local"`, `"data_uri"`, `"remote_only"`, `"local_only"`.
        unicode_ranges: Effective CSS `unicode-range` intervals (full Unicode if omitted).
        font_meta: Parsed `FontMetadata` when local or `data:` binary was inspected.
        local_fallbacks: Any `local(...)` family names declared inside `src`.
        comment_hint: Optional subset comment preceding the `@font-face` block.
    """

    index: int
    family: str
    normalized_family: str
    style: str
    weight: str
    raw_sources: tuple[str, ...]
    resolved_source: str | None
    source_kind: str
    unicode_ranges: tuple[UnicodeRange, ...]
    font_meta: FontMetadata | None = None
    local_fallbacks: tuple[str, ...] = ()
    comment_hint: str = ""

    def covers_range(self, cp: int) -> bool:
        """Check whether the `@font-face` `unicode-range` includes `cp`.

        Args:
            cp: Integer Unicode codepoint.

        Returns:
            True if any declared range covers `cp`.
        """
        return any(rng.contains(cp) for rng in self.unicode_ranges)

    def covers_effective(self, cp: int) -> bool:
        """Check effective character coverage considering both `unicode-range` and `cmap`.

        Args:
            cp: Integer Unicode codepoint.

        Returns:
            True if `unicode-range` covers `cp` and (when inspected) the binary `cmap` maps `cp`.
        """
        if not self.covers_range(cp):
            return False
        if self.font_meta is not None:
            return cp in self.font_meta.codepoints
        return True


@dataclass(frozen=True, slots=True)
class CssFontFamilyDeclaration:
    """A CSS rule `font-family` stack outside `@font-face` blocks.

    Attributes:
        selector: CSS selector text associated with the declaration.
        raw_value: Verbatim `font-family` value string.
        families: Parsed family names in stack order.
    """

    selector: str
    raw_value: str
    families: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CssAuditDocument:
    """Structured CSS `@font-face` and selector `font-family` analysis result.

    Attributes:
        path: Source CSS file path.
        rules: Ordered tuple of parsed `@font-face` rules.
        selector_declarations: Selector-level `font-family` stacks found in CSS.
        diagnostics: Non-fatal stylesheet warnings and remote-URL notices.
    """

    path: str
    rules: tuple[FontFaceRule, ...]
    selector_declarations: tuple[CssFontFamilyDeclaration, ...] = ()
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ExtractedText:
    """Visible character inventory extracted from an HTML document, text file, or string.

    Attributes:
        source: Display label or file path of the text input.
        char_counts: Ordered mapping from visible character to occurrence count.
        raw_text: Extracted visible text payload (trimmed of markup and script/style tags).
    """

    source: str
    char_counts: Mapping[str, int]
    raw_text: str

    def __post_init__(self) -> None:
        """Freeze character counts mapping against accidental mutation."""
        object.__setattr__(self, "char_counts", MappingProxyType(dict(self.char_counts)))


@dataclass(frozen=True, slots=True)
class MissingGlyph:
    """One missing or range-excluded character detected during an audit.

    Attributes:
        codepoint: Integer Unicode scalar value.
        char: Literal missing Unicode character.
        name: Official Unicode character name.
        cause: Machine-readable cause identifier.
        occurrences: Number of occurrences in inspected text (1 for locale presets).
        hint: Optional targeted remediation hint (e.g. NFD/NFC or cedilla vs comma-below).
    """

    codepoint: int
    char: str
    name: str
    cause: str
    occurrences: int = 1
    hint: str = ""


@dataclass(frozen=True, slots=True)
class TargetCheckResult:
    """Audit outcome for one target (font file or CSS family variant) and check set.

    Attributes:
        target_label: Human-readable font or CSS family/variant label.
        target_kind: `"font_file"`, `"font_stack"`, or `"css_family"`.
        check_name: Locale code or text/HTML source name.
        check_kind: `"locale"` or `"text"`.
        total_checked: Number of distinct characters evaluated.
        missing: Ordered tuple of missing glyph records.
        notes: Diagnostic notes relevant to this check.
        source_files: Source binary or CSS files inspected for this target.
    """

    target_label: str
    target_kind: str
    check_name: str
    check_kind: str
    total_checked: int
    missing: tuple[MissingGlyph, ...]
    notes: tuple[str, ...] = ()
    source_files: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        """Return True when zero characters are missing."""
        return len(self.missing) == 0

    @property
    def missing_count(self) -> int:
        """Return count of distinct missing characters for this check."""
        return len(self.missing)

    @property
    def missing_ranges(self) -> tuple[str, ...]:
        """Compress missing codepoints into CSS `unicode-range` spans."""
        return format_codepoint_ranges(item.codepoint for item in self.missing)

    @property
    def dominant_cause(self) -> str:
        """Return the primary root cause label across missing glyphs."""
        if not self.missing:
            return "CLEAN"
        counts: dict[str, int] = {}
        for item in self.missing:
            counts[item.cause] = counts.get(item.cause, 0) + 1
        return max(counts, key=lambda key: counts[key])

    @property
    def recommended_fix(self) -> str:
        """Generate a concise actionable next step based on the dominant cause."""
        if not self.missing:
            return "No action needed"
        causes = {item.cause for item in self.missing}
        if causes == {CAUSE_CSS_RANGE_EXCLUSION}:
            return "Widen @font-face unicode-range"
        if causes == {CAUSE_CSS_RANGE_REMOTE}:
            return "Include subset unicode-range in CSS"
        if CAUSE_CSS_RANGE_EXCLUSION in causes and CAUSE_MISSING_IN_FONT in causes:
            return "Add glyphs with pyftsubset & widen unicode-range"
        if CAUSE_BOTH_RANGE_AND_FONT in causes:
            return "Rebuild font subset with glyphs & update unicode-range"
        if CAUSE_NO_FONT_SOURCE in causes:
            return "Provide local/WOFF2 font url(...) instead of local() only"
        return "Rebuild font subset from full master (pyftsubset)"


@dataclass(frozen=True, slots=True)
class AuditReport:
    """Complete immutable audit report across all requested targets and checks.

    Attributes:
        mode: Audit mode (`"font"`, `"font_stack"`, `"css"`, or `"combined"`).
        targets: Ordered tuple of target/check evaluation results.
        notes: Global audit notes and CSS stack warnings.
        audited_sources: Input file paths audited (used for reporting and overwrite guards).
    """

    mode: str
    targets: tuple[TargetCheckResult, ...]
    notes: tuple[str, ...] = ()
    audited_sources: tuple[str, ...] = ()

    @property
    def has_missing(self) -> bool:
        """Return True if any checked target failed with missing glyphs."""
        return any(not target.passed for target in self.targets)

    @property
    def total_checks(self) -> int:
        """Return total number of `(target, check)` evaluations executed."""
        return len(self.targets)

    @property
    def failed_checks(self) -> int:
        """Return count of failing `(target, check)` evaluations."""
        return sum(1 for target in self.targets if not target.passed)

    @property
    def total_missing_entries(self) -> int:
        """Return sum of distinct missing character entries across all target checks."""
        return sum(target.missing_count for target in self.targets)

    @property
    def unique_missing_codepoints(self) -> int:
        """Return count of distinct missing codepoints deduplicated across targets."""
        return len({item.codepoint for target in self.targets for item in target.missing})

    @property
    def summary(self) -> dict[str, int]:
        """Return summary counts suitable for JSON, text, and Markdown reporting."""
        return {
            "targets_checked": self.total_checks,
            "targets_passed": self.total_checks - self.failed_checks,
            "targets_failed": self.failed_checks,
            "missing_entries": self.total_missing_entries,
            "unique_missing_codepoints": self.unique_missing_codepoints,
        }
