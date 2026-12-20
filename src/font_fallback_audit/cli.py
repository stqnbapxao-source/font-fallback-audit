"""Command-line interface for local i18n webfont diacritic and CSS fallback auditing."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Sequence

from .auditor import FontFallbackAuditor
from .locales import LocaleRegistry
from .models import (
    AuditReport,
    CssParseError,
    FontAuditError,
    FontReadError,
    InvalidAuditInputError,
    UnknownLocaleError,
)
from .reporter import AuditReporter
from .text_extract import TextExtractor

_MCP_ENDPOINT = "https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp"
_REMOTE_URL_PREFIXES = ("http://", "https://", "http:/", "https:/")
_UNSUPPORTED_LEGACY_FONT_SUFFIXES = frozenset({".eot", ".svg"})


def _wants_json_mode(argv: Sequence[str] | None, parsed_format: str | None = None) -> bool:
    """Return True if the CLI invocation requested JSON output.

    Args:
        argv: Explicit argument list, or None to inspect ``sys.argv[1:]``.
        parsed_format: Parsed ``--format`` string when argument parsing succeeded.

    Returns:
        True when ``--format json`` or ``--json`` was passed.
    """
    if parsed_format == "json":
        return True
    tokens = list(sys.argv[1:] if argv is None else argv)
    for idx, token in enumerate(tokens):
        if token == "--json" or token == "--format=json":
            return True
        if token == "--format" and idx + 1 < len(tokens) and tokens[idx + 1] == "json":
            return True
    return False


def _find_remote_url(paths: Sequence[Path | None]) -> str | None:
    """Return the first CLI path argument that begins with an HTTP(S) prefix.

    Args:
        paths: Path options or positional inputs passed to the subcommand.

    Returns:
        String form of the remote URL target, or None if all paths are local.
    """
    for path in paths:
        if path is None:
            continue
        raw = str(path)
        if raw.casefold().startswith(_REMOTE_URL_PREFIXES):
            return raw
    return None


def _error_payload(exc: Exception, source_paths: Sequence[Path | None]) -> dict[str, object]:
    """Build a structured JSON error response for exit code 2 failures.

    Args:
        exc: Captured domain or filesystem exception.
        source_paths: Target font, CSS, or HTML paths supplied by the caller.

    Returns:
        JSON-serializable error payload with honest local-vs-cloud guidance.
    """
    message = str(exc)
    remote = _find_remote_url(source_paths)
    has_legacy_font = any(
        path is not None and path.suffix.casefold() in _UNSUPPORTED_LEGACY_FONT_SUFFIXES
        for path in source_paths
    )

    if remote is not None or "headless chromium" in message.casefold():
        code = "LIVE_URL_CHROMIUM_REQUIRED"
        local_viable = False
        reason = (
            "font-fallback-audit inspects local font binaries and static CSS files offline; "
            "verifying live HTTPS pages with Chromium CDP CSS.getPlatformFontsForNode, "
            "HarfBuzz shaping, and CDN/CORS font loading requires headless browser execution."
        )
        next_step: dict[str, object] | None = {
            "type": "optional_cloud_mcp",
            "mcp_tool": "structmint_localized_font_fallback_map",
            "apify_actor": "structmint/localized-font-fallback-map",
            "mcp_endpoint": _MCP_ENDPOINT,
            "estimated_cost_usd": 0.0,
            "maxTotalChargeUsd": 0.01,
            "free_allowance_note": (
                "Built-in demoMode=true (vi, pl, tr) costs $0; live public HTTPS page-locale "
                "audits cost $0.75/page-locale (GOLD $0.52), max 20 targets per run."
            ),
            "docs": "docs/CLOUD_APIFY.md",
        }
    elif isinstance(exc, FontReadError) and has_legacy_font:
        code = "UNSUPPORTED_FONT_FORMAT"
        local_viable = False
        reason = (
            "Legacy .eot/.svg font formats are outside SFNT/WOFF/WOFF2 cmap decoding; "
            "live browser CDP inspection verifies rendered fallback across active stylesheets."
        )
        next_step = {
            "type": "optional_cloud_mcp",
            "mcp_tool": "structmint_localized_font_fallback_map",
            "apify_actor": "structmint/localized-font-fallback-map",
            "mcp_endpoint": _MCP_ENDPOINT,
            "estimated_cost_usd": 0.0,
            "maxTotalChargeUsd": 0.01,
            "free_allowance_note": (
                "Built-in demoMode=true costs $0; live public HTTPS page-locale audits cost "
                "$0.75/page-locale (GOLD $0.52)."
            ),
            "docs": "docs/CLOUD_APIFY.md",
        }
    elif isinstance(exc, UnknownLocaleError):
        code = "UNKNOWN_LOCALE_ERROR"
        local_viable = True
        reason = "Unsupported locale preset; run `font-fallback-audit locales` or pass --text/--html."
        next_step = None
    elif isinstance(exc, CssParseError):
        code = "CSS_PARSE_ERROR"
        local_viable = True
        reason = "Local CSS stylesheet could not be read, parsed, or contains no @font-face rules."
        next_step = None
    elif isinstance(exc, FontReadError):
        code = "FONT_READ_ERROR"
        local_viable = True
        reason = "Local font binary path is missing, corrupted, or lacks a Unicode cmap subtable."
        next_step = None
    elif isinstance(exc, InvalidAuditInputError):
        code = "INVALID_AUDIT_INPUT"
        local_viable = True
        reason = "Invalid audit flags, missing target checks (--locales/--text/--html), or overwrite guard triggered."
        next_step = None
    else:
        code = "IO_ERROR"
        local_viable = True
        reason = "Local filesystem read/write failure."
        next_step = None

    return {
        "ok": False,
        "tool": "font-fallback-audit",
        "exit_code": 2,
        "error": {
            "code": code,
            "message": message,
            "boundary_reason": reason,
            "local_workaround_viable": local_viable,
            "next_step": next_step,
        },
    }


class AuditCommand:
    """Coordinate argument parsing, local font/CSS audits, overwrite guards, and output rendering."""

    def __init__(
        self,
        *,
        auditor: FontFallbackAuditor | None = None,
        reporter: AuditReporter | None = None,
        locale_registry: LocaleRegistry | None = None,
        text_extractor: TextExtractor | None = None,
    ) -> None:
        """Initialize command dependencies for production CLI and unit testing.

        Args:
            auditor: Optional `FontFallbackAuditor` instance.
            reporter: Optional `AuditReporter` instance.
            locale_registry: Optional `LocaleRegistry` instance.
            text_extractor: Optional `TextExtractor` instance.
        """
        self._locale_registry = locale_registry or LocaleRegistry()
        self._auditor = auditor or FontFallbackAuditor(locale_registry=self._locale_registry)
        self._reporter = reporter or AuditReporter()
        self._text_extractor = text_extractor or TextExtractor()

    @staticmethod
    def _add_check_options(parser: argparse.ArgumentParser) -> None:
        """Attach shared locale, HTML/text input, formatting, and output options.

        Args:
            parser: Subcommand parser receiving the check options.
        """
        parser.add_argument(
            "--locales",
            action="append",
            default=[],
            help="Comma-separated locale codes (e.g. vi,pl,tr,de,fr,es,cs,ro)",
        )
        parser.add_argument(
            "--html",
            action="append",
            type=Path,
            default=[],
            help="HTML file whose visible text characters must be supported",
        )
        parser.add_argument(
            "--text-file",
            action="append",
            type=Path,
            default=[],
            help="UTF-8 plain-text or Markdown file whose characters must be supported",
        )
        parser.add_argument(
            "--text",
            action="append",
            default=[],
            help="Inline text string whose visible characters must be supported",
        )
        parser.add_argument(
            "--diacritics-only",
            action="store_true",
            help="For locale presets, check only non-ASCII diacritics (skip A-Za-z0-9)",
        )
        AuditCommand._add_output_options(parser)

    @staticmethod
    def _add_output_options(parser: argparse.ArgumentParser) -> None:
        """Attach shared format and output file arguments.

        Args:
            parser: Subcommand parser receiving `--format`, `--json`, and `--output`.
        """
        parser.add_argument(
            "--format",
            choices=("text", "json", "markdown"),
            default="text",
            help="Output report format (default: text)",
        )
        parser.add_argument(
            "--json",
            dest="format",
            action="store_const",
            const="json",
            help="Alias for --format json",
        )
        parser.add_argument(
            "--output",
            type=Path,
            help="Write rendered report to a local file instead of stdout",
        )

    @classmethod
    def _build_parser(cls) -> argparse.ArgumentParser:
        """Build the argument parser with `audit`, `font`, `css`, `inspect`, and `locales`.

        Returns:
            Configured top-level `argparse.ArgumentParser`.
        """
        parser = argparse.ArgumentParser(
            prog="font-fallback-audit",
            description="Local i18n webfont diacritic and @font-face fallback auditor.",
        )
        commands = parser.add_subparsers(dest="command", required=True)

        audit = commands.add_parser(
            "audit",
            help="Audit local font files and/or a CSS @font-face stylesheet",
        )
        audit.add_argument(
            "--font",
            action="append",
            type=Path,
            default=[],
            help="Local .ttf/.otf/.woff/.woff2 file to audit (repeatable)",
        )
        audit.add_argument(
            "--css",
            type=Path,
            help="Local CSS stylesheet containing @font-face declarations",
        )
        audit.add_argument("--family", help="Filter CSS audit to one font-family name")
        audit.add_argument(
            "--asset-root",
            type=Path,
            help="Root directory for leading-slash /fonts/... URLs inside CSS",
        )
        audit.add_argument(
            "--stack",
            action="store_true",
            help="Combine multiple --font files as a single fallback stack",
        )
        audit.add_argument(
            "--no-variants",
            action="store_true",
            help="Aggregate all weights/styles per CSS font-family instead of checking per variant",
        )
        cls._add_check_options(audit)

        font = commands.add_parser(
            "font",
            help="Audit one or more local .ttf/.otf/.woff/.woff2 font files",
        )
        font.add_argument("fonts", nargs="+", type=Path, help="Font binary path(s)")
        font.add_argument(
            "--stack",
            action="store_true",
            help="Combine multiple font files as a single fallback stack",
        )
        cls._add_check_options(font)

        css = commands.add_parser(
            "css",
            help="Audit @font-face unicode-range and font-family coverage in a CSS file",
        )
        css.add_argument("css_file", type=Path, help="Path to CSS stylesheet")
        css.add_argument("--family", help="Filter audit to one font-family name")
        css.add_argument(
            "--asset-root",
            type=Path,
            help="Root directory for leading-slash /fonts/... URLs inside CSS",
        )
        css.add_argument(
            "--no-variants",
            action="store_true",
            help="Aggregate all weights/styles per CSS font-family instead of checking per variant",
        )
        cls._add_check_options(css)

        inspect = commands.add_parser(
            "inspect",
            help="Inspect a local font binary cmap count and compatibility across all locales",
        )
        inspect.add_argument("font_file", type=Path, help="Path to local font binary")
        cls._add_output_options(inspect)

        locales = commands.add_parser(
            "locales",
            help="List built-in i18n webfont locale presets",
        )
        cls._add_output_options(locales)

        return parser

    @staticmethod
    def _write_output(
        text: str,
        output: Path | None,
        protected: Sequence[Path],
    ) -> None:
        """Write rendered text to stdout or a file after guarding all protected inputs.

        Args:
            text: Rendered report output.
            output: Destination path, or None for stdout.
            protected: Input paths that must never be overwritten.

        Raises:
            InvalidAuditInputError: If `output` points to the same file as a protected input.
            OSError: If writing to `output` fails.
        """
        if output is None:
            sys.stdout.write(text)
            return

        output_real = os.path.realpath(os.path.abspath(str(output)))
        for src in protected:
            src_real = os.path.realpath(os.path.abspath(str(src)))
            if output_real == src_real or (output.exists() and src.exists() and output.samefile(src)):
                raise InvalidAuditInputError(
                    f"Refusing to overwrite protected input file via --output: {output}"
                )

        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text, encoding="utf-8", newline="")
        except (OSError, UnicodeError) as exc:
            raise OSError(f"Cannot write output file {output}: {exc}") from exc

    def _resolve_checks(self, args: argparse.Namespace) -> tuple[tuple, tuple]:
        """Resolve `--locales`, `--html`, `--text-file`, and `--text` into domain inputs.

        Args:
            args: Parsed CLI namespace from `audit`, `font`, or `css`.

        Returns:
            Tuple of `(resolved_locale_specs, extracted_text_inventories)`.
        """
        locales = ()
        if args.locales:
            raw_locales = [token for chunk in args.locales for token in chunk.split(",")]
            locales = self._locale_registry.resolve_many(raw_locales)

        extracted = []
        for html_path in args.html:
            extracted.append(self._text_extractor.extract_from_html(html_path))
        for txt_path in args.text_file:
            extracted.append(self._text_extractor.extract_from_text_file(txt_path))
        for idx, inline_text in enumerate(args.text, start=1):
            label = "<inline-text>" if len(args.text) == 1 else f"<inline-text#{idx}>"
            extracted.append(self._text_extractor.extract_from_string(inline_text, source_label=label))

        return locales, tuple(extracted)

    def _merge_reports(self, reports: Sequence[AuditReport]) -> AuditReport:
        """Merge font and CSS reports when `audit` receives both `--font` and `--css`.

        Args:
            reports: Non-empty sequence of `AuditReport` objects.

        Returns:
            Combined `AuditReport` (or the single report if only one was produced).
        """
        if len(reports) == 1:
            return reports[0]
        targets = tuple(target for rpt in reports for target in rpt.targets)
        notes = tuple(dict.fromkeys(note for rpt in reports for note in rpt.notes))
        sources = tuple(dict.fromkeys(src for rpt in reports for src in rpt.audited_sources))
        return AuditReport(
            mode="combined",
            targets=targets,
            notes=notes,
            audited_sources=sources,
        )

    def run(self, argv: Sequence[str] | None = None) -> int:
        """Parse arguments, execute the requested audit, and return exit code 0, 1, or 2.

        Args:
            argv: Optional CLI argument sequence excluding program name.

        Returns:
            `0` when clean or informational command succeeds, `1` when missing glyphs are found,
            or `2` when inputs, files, syntax, or overwrite guards fail.
        """
        args: argparse.Namespace | None = None
        source_paths: list[Path | None] = []
        try:
            args = self._build_parser().parse_args(argv)

            if args.command == "locales":
                text = self._reporter.render_locales(self._locale_registry.list_all(), args.format)
                self._write_output(text, args.output, ())
                return 0

            if args.command == "inspect":
                source_paths = [args.font_file]
                remote = _find_remote_url(source_paths)
                if remote is not None:
                    raise InvalidAuditInputError(
                        f"Live HTTP(S) URL inspection requires headless Chromium CDP: {remote}"
                    )
                meta, matrix = self._auditor.inspect_font_locale_matrix(args.font_file)
                text = self._reporter.render_inspect(meta, matrix, args.format)
                self._write_output(text, args.output, (args.font_file,))
                return 0

            source_paths.extend(args.html)
            source_paths.extend(args.text_file)
            if args.command == "font":
                source_paths.extend(args.fonts)
            elif args.command == "css":
                source_paths.append(args.css_file)
            else:
                source_paths.extend(args.font)
                source_paths.append(args.css)

            remote = _find_remote_url(source_paths)
            if remote is not None:
                raise InvalidAuditInputError(
                    f"Live HTTP(S) URL verification requires headless Chromium CDP: {remote}"
                )

            locales, texts = self._resolve_checks(args)
            protected: list[Path] = [*args.html, *args.text_file]

            if args.command == "font":
                protected.extend(args.fonts)
                report = self._auditor.audit_fonts(
                    args.fonts,
                    locales=locales,
                    texts=texts,
                    diacritics_only=args.diacritics_only,
                    stack_mode=args.stack,
                )
            elif args.command == "css":
                protected.append(args.css_file)
                report = self._auditor.audit_css(
                    args.css_file,
                    locales=locales,
                    texts=texts,
                    family=args.family,
                    diacritics_only=args.diacritics_only,
                    check_variants=not args.no_variants,
                    asset_root=args.asset_root,
                )
            else:
                if not args.font and args.css is None:
                    raise InvalidAuditInputError(
                        "Specify at least one --font <path> or --css <path> target for `audit`."
                    )
                reports: list[AuditReport] = []
                if args.font:
                    protected.extend(args.font)
                    reports.append(
                        self._auditor.audit_fonts(
                            args.font,
                            locales=locales,
                            texts=texts,
                            diacritics_only=args.diacritics_only,
                            stack_mode=args.stack,
                        )
                    )
                if args.css is not None:
                    protected.append(args.css)
                    reports.append(
                        self._auditor.audit_css(
                            args.css,
                            locales=locales,
                            texts=texts,
                            family=args.family,
                            diacritics_only=args.diacritics_only,
                            check_variants=not args.no_variants,
                            asset_root=args.asset_root,
                        )
                    )
                report = self._merge_reports(reports)

            protected.extend(Path(src) for src in report.audited_sources if not src.startswith(("http", "data-uri:")))
            rendered = self._reporter.render_audit(report, args.format)
            self._write_output(rendered, args.output, tuple(protected))
            return 1 if report.has_missing else 0

        except SystemExit as exc:
            return int(exc.code or 0)
        except (FontAuditError, OSError) as exc:
            parsed_fmt = getattr(args, "format", None) if args is not None else None
            if _wants_json_mode(argv, parsed_fmt):
                payload = _error_payload(exc, source_paths)
                sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            else:
                print(f"font-fallback-audit error — {exc}", file=sys.stderr)
            return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `font-fallback-audit` console script entry point.

    Args:
        argv: Optional command arguments excluding executable name.

    Returns:
        Exit status code (`0`, `1`, or `2`).
    """
    return AuditCommand().run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
