"""Core webfont diacritic and CSS fallback audit engine."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Callable, Sequence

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
    ExtractedText,
    FontFaceRule,
    FontMetadata,
    InvalidAuditInputError,
    LocaleSpec,
    MissingGlyph,
    TargetCheckResult,
    unicode_char_name,
)

_CSS_GENERIC_FAMILIES = frozenset(
    {
        "sans-serif",
        "serif",
        "monospace",
        "cursive",
        "fantasy",
        "system-ui",
        "ui-sans-serif",
        "ui-serif",
        "ui-monospace",
        "ui-rounded",
        "emoji",
        "math",
        "fangsong",
        "-apple-system",
        "blinkmacsystemfont",
        "inherit",
        "initial",
        "unset",
        "revert",
    }
)

_ROMANIAN_COMMA_TO_CEDILLA = {
    "ș": "ş",
    "Ș": "Ş",
    "ț": "ţ",
    "Ț": "Ţ",
}


class FontFallbackAuditor:
    """Audit local font binaries and CSS `@font-face` rules against i18n locales or text."""

    def __init__(
        self,
        *,
        font_inspector: FontInspector | None = None,
        css_analyzer: CssFontAnalyzer | None = None,
        locale_registry: LocaleRegistry | None = None,
    ) -> None:
        """Initialize the auditor with reusable domain components.

        Args:
            font_inspector: Optional `FontInspector` instance.
            css_analyzer: Optional `CssFontAnalyzer` instance.
            locale_registry: Optional `LocaleRegistry` instance.
        """
        self._font_inspector = font_inspector or FontInspector()
        self._css_analyzer = css_analyzer or CssFontAnalyzer(self._font_inspector)
        self._locale_registry = locale_registry or LocaleRegistry()

    def audit_fonts(
        self,
        font_paths: Sequence[Path],
        *,
        locales: Sequence[LocaleSpec] = (),
        texts: Sequence[ExtractedText] = (),
        diacritics_only: bool = False,
        stack_mode: bool = False,
    ) -> AuditReport:
        """Audit one or more local `.ttf`/`.otf`/`.woff`/`.woff2` binaries.

        Args:
            font_paths: Local font paths to inspect.
            locales: Locale specifications to audit against.
            texts: Extracted HTML/text character inventories to audit against.
            diacritics_only: Check only non-ASCII diacritics for locale presets.
            stack_mode: Combine multiple font paths as a single fallback stack when True.

        Returns:
            Immutable `AuditReport` containing per-target/check results.

        Raises:
            InvalidAuditInputError: If no font paths or no audit targets (`locales`/`texts`) exist.
            FontReadError: If any font file is missing, unreadable, or invalid.
        """
        if not font_paths:
            raise InvalidAuditInputError("At least one font file path is required.")
        self._ensure_checks_present(locales, texts)

        metas = tuple(self._font_inspector.inspect_file(path) for path in font_paths)
        results: list[TargetCheckResult] = []
        notes: list[str] = []

        if stack_mode:
            stack_label = " + ".join(meta.family_name for meta in metas)
            union_cps = frozenset().union(*(meta.codepoints for meta in metas))
            has_gpos = any(meta.has_gpos for meta in metas)
            sources = tuple(meta.source for meta in metas)
            results.extend(
                self._run_checks_for_target(
                    target_label=stack_label,
                    target_kind="font_stack",
                    source_files=sources,
                    available_codepoints=union_cps,
                    has_gpos=has_gpos,
                    classifier=lambda cp, cps=union_cps: (cp in cps, CAUSE_MISSING_IN_FONT),
                    locales=locales,
                    texts=texts,
                    diacritics_only=diacritics_only,
                )
            )
            mode = "font_stack"
        else:
            for meta in metas:
                label = f"{meta.family_name} ({meta.font_format})"
                results.extend(
                    self._run_checks_for_target(
                        target_label=label,
                        target_kind="font_file",
                        source_files=(meta.source,),
                        available_codepoints=meta.codepoints,
                        has_gpos=meta.has_gpos,
                        classifier=lambda cp, cps=meta.codepoints: (
                            cp in cps,
                            CAUSE_MISSING_IN_FONT,
                        ),
                        locales=locales,
                        texts=texts,
                        diacritics_only=diacritics_only,
                    )
                )
            mode = "font"

        return AuditReport(
            mode=mode,
            targets=tuple(results),
            notes=tuple(notes),
            audited_sources=tuple(str(p) for p in font_paths),
        )

    def audit_css(
        self,
        css_path: Path,
        *,
        locales: Sequence[LocaleSpec] = (),
        texts: Sequence[ExtractedText] = (),
        family: str | None = None,
        diacritics_only: bool = False,
        check_variants: bool = True,
        asset_root: Path | None = None,
    ) -> AuditReport:
        """Audit CSS `@font-face` `unicode-range` and `font-family` coverage.

        Args:
            css_path: Path to local CSS file containing `@font-face` declarations.
            locales: Locale specifications to audit against.
            texts: Extracted HTML/text character inventories to audit against.
            family: Optional `font-family` name filter.
            diacritics_only: Check only non-ASCII diacritics for locale presets.
            check_variants: Group `@font-face` rules by `(family, style, weight)` when True,
                or by `family` alone when False.
            asset_root: Optional root directory for leading-slash `/fonts/...` CSS URLs.

        Returns:
            Immutable `AuditReport` with CSS/font root-cause attribution.

        Raises:
            InvalidAuditInputError: If no checks are specified or `--family` is not found.
            CssParseError: If the CSS file is invalid or lacks `@font-face`.
            FontReadError: If a linked local font file cannot be loaded.
        """
        self._ensure_checks_present(locales, texts)
        doc = self._css_analyzer.analyze_file(css_path, asset_root=asset_root)
        rules = self._filter_rules_by_family(doc, family)
        buckets = self._group_css_rules(rules, check_variants=check_variants)

        results: list[TargetCheckResult] = []
        audited_sources: list[str] = [str(css_path)]

        for label, bucket_rules in buckets:
            union_cps = frozenset().union(
                *(r.font_meta.codepoints for r in bucket_rules if r.font_meta is not None)
            )
            has_gpos = any(r.font_meta.has_gpos for r in bucket_rules if r.font_meta is not None)
            bucket_sources = tuple(
                dict.fromkeys(r.resolved_source for r in bucket_rules if r.resolved_source)
            )
            for src in bucket_sources:
                if src not in audited_sources and not src.startswith(("http://", "https://", "data-uri:")):
                    audited_sources.append(src)

            results.extend(
                self._run_checks_for_target(
                    target_label=label,
                    target_kind="css_family",
                    source_files=bucket_sources,
                    available_codepoints=union_cps,
                    has_gpos=has_gpos,
                    classifier=lambda cp, grp=bucket_rules: self._classify_css_codepoint(grp, cp),
                    locales=locales,
                    texts=texts,
                    diacritics_only=diacritics_only,
                )
            )

        notes = list(doc.diagnostics)
        notes.extend(self._check_selector_family_declarations(doc))

        return AuditReport(
            mode="css",
            targets=tuple(results),
            notes=tuple(dict.fromkeys(notes)),
            audited_sources=tuple(audited_sources),
        )

    def inspect_font_locale_matrix(
        self,
        font_path: Path,
    ) -> tuple[FontMetadata, tuple[tuple[LocaleSpec, int, int], ...]]:
        """Inspect a font file and compute coverage counts across all built-in locales.

        Args:
            font_path: Local `.ttf`/`.otf`/`.woff`/`.woff2` font file path.

        Returns:
            Tuple of `(FontMetadata, tuple of (LocaleSpec, covered_diacritics, total_diacritics))`.

        Raises:
            FontReadError: If the font file is unreadable or invalid.
        """
        meta = self._font_inspector.inspect_file(font_path)
        matrix = []
        for spec in self._locale_registry.list_all():
            covered = sum(1 for ch in spec.diacritics if ord(ch) in meta.codepoints)
            matrix.append((spec, covered, len(spec.diacritics)))
        return meta, tuple(matrix)

    @staticmethod
    def _ensure_checks_present(
        locales: Sequence[LocaleSpec],
        texts: Sequence[ExtractedText],
    ) -> None:
        """Validate that at least one locale or text/HTML check target was requested.

        Args:
            locales: Resolved locale specifications.
            texts: Extracted HTML/text character inventories.

        Raises:
            InvalidAuditInputError: If both `locales` and `texts` are empty.
        """
        if not locales and not texts:
            raise InvalidAuditInputError(
                "Specify at least one check via --locales, --html, --text-file, or --text."
            )

    @staticmethod
    def _filter_rules_by_family(
        doc: CssAuditDocument,
        family: str | None,
    ) -> tuple[FontFaceRule, ...]:
        """Filter `@font-face` rules to a single requested family if specified.

        Args:
            doc: Parsed CSS audit document.
            family: Optional `font-family` name filter.

        Returns:
            Matching tuple of `FontFaceRule` objects (or all rules if `family` is None).

        Raises:
            InvalidAuditInputError: If `family` does not match any `@font-face` rule.
        """
        if not family:
            return doc.rules
        target = " ".join(family.casefold().split())
        matched = tuple(rule for rule in doc.rules if rule.normalized_family == target)
        if not matched:
            available = ", ".join(dict.fromkeys(rule.family for rule in doc.rules))
            raise InvalidAuditInputError(
                f"Font family {family!r} not found in {doc.path}; available families: {available}"
            )
        return matched

    @staticmethod
    def _group_css_rules(
        rules: Sequence[FontFaceRule],
        *,
        check_variants: bool,
    ) -> list[tuple[str, tuple[FontFaceRule, ...]]]:
        """Group `@font-face` rules into logical font family or family/style/weight buckets.

        Args:
            rules: Filtered sequence of `FontFaceRule` objects.
            check_variants: When True, group by `(family, style, weight)`; otherwise by `family`.

        Returns:
            List of `(display_label, grouped_rules_tuple)` pairs in stylesheet order.
        """
        grouped: dict[tuple[str, ...], list[FontFaceRule]] = {}
        for rule in rules:
            key = (
                (rule.normalized_family, rule.style, rule.weight)
                if check_variants
                else (rule.normalized_family,)
            )
            grouped.setdefault(key, []).append(rule)

        buckets: list[tuple[str, tuple[FontFaceRule, ...]]] = []
        for bucket_rules in grouped.values():
            head = bucket_rules[0]
            label = (
                f"{head.family} ({head.style} {head.weight})"
                if check_variants
                else head.family
            )
            buckets.append((label, tuple(bucket_rules)))
        return buckets

    @staticmethod
    def _classify_css_codepoint(
        rules: tuple[FontFaceRule, ...],
        cp: int,
    ) -> tuple[bool, str]:
        """Evaluate CSS `unicode-range` + binary `cmap` coverage and pinpoint cause if missing.

        Args:
            rules: `@font-face` rules belonging to one family/variant bucket.
            cp: Unicode scalar codepoint integer to evaluate.

        Returns:
            Tuple of `(is_covered, cause_if_missing)`.
        """
        if any(rule.covers_effective(cp) for rule in rules):
            return True, ""

        if all(rule.source_kind == "local_only" for rule in rules):
            return False, CAUSE_NO_FONT_SOURCE
        if all(rule.source_kind == "remote_only" for rule in rules):
            return False, CAUSE_CSS_RANGE_REMOTE

        any_range = any(rule.covers_range(cp) for rule in rules)
        any_cmap = any(
            rule.font_meta is not None and cp in rule.font_meta.codepoints for rule in rules
        )
        if any_cmap and not any_range:
            return False, CAUSE_CSS_RANGE_EXCLUSION
        if any_range and not any_cmap:
            return False, CAUSE_MISSING_IN_FONT
        return False, CAUSE_BOTH_RANGE_AND_FONT

    @staticmethod
    def _check_selector_family_declarations(doc: CssAuditDocument) -> list[str]:
        """Warn when CSS selectors reference a custom primary font family lacking `@font-face`.

        Args:
            doc: Parsed CSS audit document.

        Returns:
            List of human-readable warning strings for unmatched primary `font-family` rules.
        """
        declared = {rule.normalized_family for rule in doc.rules}
        warnings: list[str] = []
        for decl in doc.selector_declarations:
            if not decl.families:
                continue
            primary = decl.families[0]
            normalized = " ".join(primary.casefold().split())
            if normalized in _CSS_GENERIC_FAMILIES or normalized in declared:
                continue
            warnings.append(
                f"CSS selector '{decl.selector}' uses primary font-family '{primary}' "
                f"which has no @font-face rule in {Path(doc.path).name}."
            )
        return warnings

    def _run_checks_for_target(
        self,
        *,
        target_label: str,
        target_kind: str,
        source_files: tuple[str, ...],
        available_codepoints: frozenset[int],
        has_gpos: bool,
        classifier: Callable[[int], tuple[bool, str]],
        locales: Sequence[LocaleSpec],
        texts: Sequence[ExtractedText],
        diacritics_only: bool,
    ) -> list[TargetCheckResult]:
        """Run all requested locale and text checks against one unified target classifier.

        Args:
            target_label: Display label for the audited font, stack, or CSS family.
            target_kind: Target category (`"font_file"`, `"font_stack"`, or `"css_family"`).
            source_files: Inspected binary or CSS paths associated with the target.
            available_codepoints: Union of mapped codepoints across inspected binaries.
            has_gpos: True if any inspected binary defines an OpenType `GPOS` table.
            classifier: Predicate returning `(is_covered, cause)` for a codepoint integer.
            locales: Locale specifications to evaluate.
            texts: Extracted HTML/text character inventories to evaluate.
            diacritics_only: Skip basic ASCII checks for locale presets when True.

        Returns:
            List of `TargetCheckResult` outcomes, one per locale and per text inventory.
        """
        results: list[TargetCheckResult] = []

        for spec in locales:
            chars = spec.required_characters(diacritics_only=diacritics_only)
            items = [(ch, 1) for ch in chars]
            results.append(
                self._evaluate_items(
                    items=items,
                    target_label=target_label,
                    target_kind=target_kind,
                    check_name=spec.code,
                    check_kind="locale",
                    source_files=source_files,
                    available_codepoints=available_codepoints,
                    has_gpos=has_gpos,
                    classifier=classifier,
                    raw_text="",
                )
            )

        for extracted in texts:
            items = list(extracted.char_counts.items())
            results.append(
                self._evaluate_items(
                    items=items,
                    target_label=target_label,
                    target_kind=target_kind,
                    check_name=extracted.source,
                    check_kind="text",
                    source_files=source_files,
                    available_codepoints=available_codepoints,
                    has_gpos=has_gpos,
                    classifier=classifier,
                    raw_text=extracted.raw_text,
                )
            )

        return results

    @staticmethod
    def _evaluate_items(
        *,
        items: Sequence[tuple[str, int]],
        target_label: str,
        target_kind: str,
        check_name: str,
        check_kind: str,
        source_files: tuple[str, ...],
        available_codepoints: frozenset[int],
        has_gpos: bool,
        classifier: Callable[[int], tuple[bool, str]],
        raw_text: str,
    ) -> TargetCheckResult:
        """Evaluate character items, building `MissingGlyph` entries and domain diagnostics.

        Args:
            items: Sequence of `(character, occurrence_count)` pairs to check.
            target_label: Display label for the audited target.
            target_kind: Target category (`"font_file"`, `"font_stack"`, or `"css_family"`).
            check_name: Locale code or text source identifier.
            check_kind: `"locale"` or `"text"`.
            source_files: Inspected file paths for the target.
            available_codepoints: Union of mapped codepoints across inspected binaries.
            has_gpos: True when an OpenType `GPOS` table is present.
            classifier: Predicate returning `(is_covered, cause)` for a codepoint integer.
            raw_text: Raw extracted text used for NFD/NFC diagnostic checks.

        Returns:
            Populated `TargetCheckResult` for this target/check pair.
        """
        missing: list[MissingGlyph] = []
        notes: list[str] = []
        cedilla_trap_noted = False
        combining_in_text = False
        nfc_hint_noted = False

        for ch, occurrences in items:
            cp = ord(ch)
            if unicodedata.category(ch).startswith("M"):
                combining_in_text = True
            covered, cause = classifier(cp)
            if covered:
                continue

            hint = ""
            cedilla_alt = _ROMANIAN_COMMA_TO_CEDILLA.get(ch)
            if cedilla_alt is not None and ord(cedilla_alt) in available_codepoints:
                hint = f"Contains cedilla {cedilla_alt!r} instead of comma-below {ch!r}"
                if not cedilla_trap_noted:
                    notes.append(
                        "Font maps Turkish cedilla ş/ţ (U+015E-0163) instead of Romanian comma-below ș/ț (U+0218-021B)."
                    )
                    cedilla_trap_noted = True

            if check_kind == "text" and unicodedata.category(ch).startswith("M"):
                hint = "Combining mark missing; check NFC normalization or add mark glyph"
                if not nfc_hint_noted and raw_text:
                    nfc_text = unicodedata.normalize("NFC", raw_text)
                    if nfc_text != raw_text:
                        notes.append(
                            "Input text contains decomposed (NFD) combining marks; verify NFC normalization or mark glyphs."
                        )
                        nfc_hint_noted = True
            elif check_kind == "text" and not hint:
                nfd = unicodedata.normalize("NFD", ch)
                if len(nfd) > 1 and all(ord(part) in available_codepoints for part in nfd):
                    hint = "Precomposed NFC glyph missing; NFD base + combining mark exist in font"

            missing.append(
                MissingGlyph(
                    codepoint=cp,
                    char=ch,
                    name=unicode_char_name(ch),
                    cause=cause,
                    occurrences=occurrences,
                    hint=hint,
                )
            )

        if combining_in_text and available_codepoints and not has_gpos:
            notes.append(
                "Inspected font lacks a GPOS table; NFD combining diacritics may misalign visually."
            )

        return TargetCheckResult(
            target_label=target_label,
            target_kind=target_kind,
            check_name=check_name,
            check_kind=check_kind,
            total_checked=len(items),
            missing=tuple(missing),
            notes=tuple(dict.fromkeys(notes)),
            source_files=source_files,
        )
