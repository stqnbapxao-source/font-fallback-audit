"""Local i18n webfont diacritic and CSS `@font-face` fallback auditing toolkit."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .auditor import FontFallbackAuditor
from .css_analyzer import CssFontAnalyzer
from .font_inspector import FontInspector
from .locales import LocaleRegistry
from .models import (
    CAUSE_BOTH_RANGE_AND_FONT,
    CAUSE_CSS_RANGE_EXCLUSION,
    CAUSE_CSS_RANGE_REMOTE,
    CAUSE_MISSING_IN_FONT,
    CAUSE_NO_FONT_SOURCE,
    AuditReport,
    CssAuditDocument,
    CssFontFamilyDeclaration,
    CssParseError,
    ExtractedText,
    FontAuditError,
    FontFaceRule,
    FontMetadata,
    FontReadError,
    InvalidAuditInputError,
    LocaleSpec,
    MissingGlyph,
    TargetCheckResult,
    UnicodeRange,
    UnknownLocaleError,
    format_codepoint,
    format_codepoint_ranges,
)
from .reporter import AuditReporter
from .text_extract import TextExtractor

if TYPE_CHECKING:
    from .cli import AuditCommand, main

__version__ = "0.1.0"


def __getattr__(name: str) -> Any:
    """Lazily expose CLI symbols so `python -m font_fallback_audit.cli` avoids runpy warnings.

    Args:
        name: Requested attribute name from package namespace.

    Returns:
        Exported CLI symbol (`AuditCommand` or `main`).

    Raises:
        AttributeError: If `name` is not exported by `font_fallback_audit`.
    """
    if name in {"AuditCommand", "main"}:
        from .cli import AuditCommand, main

        return AuditCommand if name == "AuditCommand" else main
    raise AttributeError(f"module 'font_fallback_audit' has no attribute {name!r}")


__all__ = [
    "__version__",
    "AuditCommand",
    "AuditReport",
    "AuditReporter",
    "CAUSE_BOTH_RANGE_AND_FONT",
    "CAUSE_CSS_RANGE_EXCLUSION",
    "CAUSE_CSS_RANGE_REMOTE",
    "CAUSE_MISSING_IN_FONT",
    "CAUSE_NO_FONT_SOURCE",
    "CssAuditDocument",
    "CssFontAnalyzer",
    "CssFontFamilyDeclaration",
    "CssParseError",
    "ExtractedText",
    "FontAuditError",
    "FontFaceRule",
    "FontFallbackAuditor",
    "FontInspector",
    "FontMetadata",
    "FontReadError",
    "InvalidAuditInputError",
    "LocaleRegistry",
    "LocaleSpec",
    "MissingGlyph",
    "TargetCheckResult",
    "TextExtractor",
    "UnicodeRange",
    "UnknownLocaleError",
    "format_codepoint",
    "format_codepoint_ranges",
    "main",
]
