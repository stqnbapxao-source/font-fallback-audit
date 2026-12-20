"""Command-line interface for local i18n webfont diacritic and CSS fallback auditing."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence

from .auditor import FontFallbackAuditor
from .locales import LocaleRegistry
from .models import AuditReport, FontAuditError, InvalidAuditInputError
from .reporter import AuditReporter
from .text_extract import TextExtractor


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
        try:
            args = self._build_parser().parse_args(argv)

            if args.command == "locales":
                text = self._reporter.render_locales(self._locale_registry.list_all(), args.format)
                self._write_output(text, args.output, ())
                return 0

            if args.command == "inspect":
                meta, matrix = self._auditor.inspect_font_locale_matrix(args.font_file)
                text = self._reporter.render_inspect(meta, matrix, args.format)
                self._write_output(text, args.output, (args.font_file,))
                return 0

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
