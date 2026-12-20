"""Deterministic JSON, plain-text, and Markdown PR table report renderers."""

from __future__ import annotations

import json
from typing import Sequence

from .models import (
    AuditReport,
    FontMetadata,
    LocaleSpec,
    TargetCheckResult,
    format_codepoint,
)


def _escape_md_cell(value: str) -> str:
    """Escape pipe delimiters and collapse line breaks inside Markdown table cells.

    Args:
        value: Raw cell text.

    Returns:
        Single-line Markdown-safe cell string.
    """
    return " ".join(value.replace("|", r"\|").splitlines())


def _sample_chars(target: TargetCheckResult, limit: int = 8) -> str:
    """Format a compact readable sample of missing characters.

    Args:
        target: Evaluated target check result.
        limit: Maximum number of sample characters to display inline.

    Returns:
        Formatted missing character summary or `"—"` when none are missing.
    """
    if not target.missing:
        return "—"
    preview = ", ".join(item.char for item in target.missing[:limit])
    extra = target.missing_count - limit
    if extra > 0:
        return f"{target.missing_count} ({preview}, ... +{extra} more)"
    return f"{target.missing_count} ({preview})"


def _sample_ranges(target: TargetCheckResult, limit: int = 4) -> str:
    """Format compact Unicode range spans with truncation indicator for tables.

    Args:
        target: Evaluated target check result.
        limit: Maximum number of Unicode range spans to display inline.

    Returns:
        Formatted codepoint ranges or `"—"` when clean.
    """
    ranges = target.missing_ranges
    if not ranges:
        return "—"
    head = ", ".join(ranges[:limit])
    extra = len(ranges) - limit
    if extra > 0:
        return f"{head} (+{extra} more)"
    return head


class AuditReporter:
    """Render `AuditReport`, font inspection, and locale metadata in text, JSON, or Markdown."""

    def render_audit(self, report: AuditReport, fmt: str) -> str:
        """Render an `AuditReport` in the requested output format.

        Args:
            report: Completed `AuditReport`.
            fmt: Output format (`"text"`, `"json"`, or `"markdown"`).

        Returns:
            Newline-terminated formatted report string.
        """
        if fmt == "json":
            return self.render_json(report)
        if fmt == "markdown":
            return self.render_markdown(report)
        return self.render_text(report)

    @staticmethod
    def render_json(report: AuditReport) -> str:
        """Serialize the complete `AuditReport` to indented UTF-8 JSON.

        Args:
            report: Completed `AuditReport`.

        Returns:
            JSON string ending with a newline.
        """
        payload = {
            "mode": report.mode,
            "status": "FAIL" if report.has_missing else "PASS",
            "has_missing": report.has_missing,
            "summary": report.summary,
            "audited_sources": list(report.audited_sources),
            "notes": list(report.notes),
            "targets": [
                {
                    "target_label": target.target_label,
                    "target_kind": target.target_kind,
                    "check_name": target.check_name,
                    "check_kind": target.check_kind,
                    "passed": target.passed,
                    "total_checked": target.total_checked,
                    "missing_count": target.missing_count,
                    "dominant_cause": target.dominant_cause,
                    "recommended_fix": target.recommended_fix,
                    "missing_ranges": list(target.missing_ranges),
                    "source_files": list(target.source_files),
                    "notes": list(target.notes),
                    "missing": [
                        {
                            "codepoint": format_codepoint(item.codepoint),
                            "char": item.char,
                            "name": item.name,
                            "cause": item.cause,
                            "occurrences": item.occurrences,
                            "hint": item.hint,
                        }
                        for item in target.missing
                    ],
                }
                for target in report.targets
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    @staticmethod
    def render_markdown(report: AuditReport) -> str:
        """Render a clean Markdown PR summary table.

        Args:
            report: Completed `AuditReport`.

        Returns:
            Markdown report ending with a newline.
        """
        status_text = "FAIL (missing glyphs detected)" if report.has_missing else "PASS (0 missing glyphs)"
        lines = [
            "## Font fallback audit",
            "",
            f"- status = {status_text}",
        ]
        lines.extend(f"- {name} = {value}" for name, value in report.summary.items())

        if report.targets:
            lines.extend(
                [
                    "",
                    "| Target | Check | Status | Missing | Codepoints | Recommended Fix |",
                    "| --- | --- | --- | --- | --- | --- |",
                ]
            )
            for target in report.targets:
                status_cell = "PASS" if target.passed else f"FAIL ({target.dominant_cause})"
                row = (
                    _escape_md_cell(target.target_label),
                    _escape_md_cell(target.check_name),
                    _escape_md_cell(status_cell),
                    _escape_md_cell(_sample_chars(target)),
                    _escape_md_cell(_sample_ranges(target)),
                    _escape_md_cell(target.recommended_fix),
                )
                lines.append(f"| {' | '.join(row)} |")

        all_notes = list(report.notes)
        for target in report.targets:
            for note in target.notes:
                tagged = f"[{target.target_label} / {target.check_name}] {note}"
                if tagged not in all_notes:
                    all_notes.append(tagged)

        if all_notes:
            lines.append("")
            lines.extend(f"- Note: {note}" for note in all_notes)

        return "\n".join(lines).rstrip() + "\n"

    @staticmethod
    def render_text(report: AuditReport) -> str:
        """Render a concise plain-text report suitable for terminals and CI logs.

        Args:
            report: Completed `AuditReport`.

        Returns:
            Plain-text report ending with a newline.
        """
        status_text = "FAIL (missing glyphs detected)" if report.has_missing else "PASS (0 missing glyphs)"
        lines = ["Font fallback audit", "", f"status = {status_text}"]
        lines.extend(f"{name} = {value}" for name, value in report.summary.items())

        if report.targets:
            lines.append("")
            for target in report.targets:
                state = "PASS" if target.passed else f"FAIL [{target.dominant_cause}]"
                lines.append(
                    f"- {target.target_label} | {target.check_name}: {state} "
                    f"({target.missing_count}/{target.total_checked} missing)"
                )
                if not target.passed:
                    lines.append(f"  missing: {_sample_chars(target, limit=12)}")
                    lines.append(f"  ranges:  {_sample_ranges(target, limit=8)}")
                    lines.append(f"  fix:     {target.recommended_fix}")
                for note in target.notes:
                    lines.append(f"  note:    {note}")

        if report.notes:
            lines.append("")
            lines.extend(f"Note: {note}" for note in report.notes)

        return "\n".join(lines).rstrip() + "\n"

    @staticmethod
    def render_inspect(
        meta: FontMetadata,
        locale_matrix: Sequence[tuple[LocaleSpec, int, int]],
        fmt: str,
    ) -> str:
        """Render single-font metadata and built-in locale compatibility matrix.

        Args:
            meta: Extracted `FontMetadata`.
            locale_matrix: Sequence of `(LocaleSpec, covered_count, total_diacritics)`.
            fmt: Output format (`"text"`, `"json"`, or `"markdown"`).

        Returns:
            Formatted inspection summary ending with a newline.
        """
        if fmt == "json":
            payload = {
                "source": meta.source,
                "family_name": meta.family_name,
                "subfamily_name": meta.subfamily_name,
                "postscript_name": meta.postscript_name,
                "format": meta.font_format,
                "weight_class": meta.weight_class,
                "is_italic": meta.is_italic,
                "glyph_count": meta.glyph_count,
                "cmap_count": meta.cmap_count,
                "has_gpos": meta.has_gpos,
                "has_gsub": meta.has_gsub,
                "locales": [
                    {
                        "code": spec.code,
                        "name": spec.name,
                        "covered_diacritics": covered,
                        "total_diacritics": total,
                        "ready": covered == total,
                    }
                    for spec, covered, total in locale_matrix
                ],
            }
            return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

        if fmt == "markdown":
            lines = [
                f"## Font inspection: {_escape_md_cell(meta.family_name)}",
                "",
                f"- source = {meta.source}",
                f"- format = {meta.font_format}",
                f"- subfamily = {meta.subfamily_name}",
                f"- weight_class = {meta.weight_class}",
                f"- is_italic = {meta.is_italic}",
                f"- glyph_count = {meta.glyph_count}",
                f"- cmap_codepoints = {meta.cmap_count}",
                f"- opentype_tables = GPOS:{meta.has_gpos}, GSUB:{meta.has_gsub}",
                "",
                "| Locale | Language | Diacritics Covered | Status |",
                "| --- | --- | --- | --- |",
            ]
            for spec, covered, total in locale_matrix:
                status = "READY" if covered == total else "MISSING"
                lines.append(f"| {spec.code} | {spec.name} | {covered}/{total} | {status} |")
            return "\n".join(lines) + "\n"

        lines = [
            f"Font inspection: {meta.family_name}",
            f"source = {meta.source}",
            f"format = {meta.font_format}",
            f"subfamily = {meta.subfamily_name} (weight={meta.weight_class}, italic={meta.is_italic})",
            f"glyph_count = {meta.glyph_count}",
            f"cmap_codepoints = {meta.cmap_count}",
            f"opentype_tables = GPOS:{meta.has_gpos}, GSUB:{meta.has_gsub}",
            "",
            "Built-in locale diacritic coverage:",
        ]
        for spec, covered, total in locale_matrix:
            status = "READY" if covered == total else "MISSING"
            lines.append(f"- {spec.code} ({spec.name}): {covered}/{total} [{status}]")
        return "\n".join(lines) + "\n"

    @staticmethod
    def render_locales(locales: Sequence[LocaleSpec], fmt: str) -> str:
        """Render supported built-in locale presets.

        Args:
            locales: Sequence of `LocaleSpec` definitions.
            fmt: Output format (`"text"`, `"json"`, or `"markdown"`).

        Returns:
            Formatted locale catalog ending with a newline.
        """
        if fmt == "json":
            payload = [
                {
                    "code": spec.code,
                    "name": spec.name,
                    "diacritic_count": len(spec.diacritics),
                    "total_required": len(spec.all_characters),
                    "sample_diacritics": "".join(spec.diacritics[:12]),
                    "notes": spec.notes,
                }
                for spec in locales
            ]
            return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

        if fmt == "markdown":
            lines = [
                "## Supported built-in locales",
                "",
                "| Code | Language | Diacritics | Sample | Notes |",
                "| --- | --- | --- | --- | --- |",
            ]
            for spec in locales:
                sample = _escape_md_cell(" ".join(spec.diacritics[:8]))
                lines.append(
                    f"| {spec.code} | {spec.name} | {len(spec.diacritics)} | {sample} | {_escape_md_cell(spec.notes)} |"
                )
            return "\n".join(lines) + "\n"

        lines = ["Supported built-in locales:", ""]
        for spec in locales:
            sample = " ".join(spec.diacritics[:8])
            lines.append(f"- {spec.code} ({spec.name}): {len(spec.diacritics)} diacritics [{sample}]")
        return "\n".join(lines) + "\n"
