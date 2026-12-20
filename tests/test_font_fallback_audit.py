"""Comprehensive offline tests for font binary inspection, CSS analysis, CLI, and Action safety."""

from __future__ import annotations

import base64
import json
import re
from io import BytesIO
from pathlib import Path

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

from font_fallback_audit import (
    CAUSE_BOTH_RANGE_AND_FONT,
    CAUSE_CSS_RANGE_EXCLUSION,
    CAUSE_CSS_RANGE_REMOTE,
    CAUSE_MISSING_IN_FONT,
    CAUSE_NO_FONT_SOURCE,
    AuditReporter,
    CssFontAnalyzer,
    CssParseError,
    FontFallbackAuditor,
    FontInspector,
    FontReadError,
    InvalidAuditInputError,
    LocaleRegistry,
    TextExtractor,
    UnknownLocaleError,
    format_codepoint_ranges,
    main,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = REPO_ROOT / "examples"


def _make_ttf_bytes(
    codepoints: list[int],
    *,
    family: str = "SynthSans",
    style: str = "Regular",
    weight: int = 400,
    flavor: str | None = None,
) -> bytes:
    """Build minimal valid TTF, WOFF, or WOFF2 font bytes in memory."""
    unique = sorted(set(codepoints))
    order = [".notdef"] + [f"uni{cp:04X}" for cp in unique]
    cmap = {cp: f"uni{cp:04X}" for cp in unique}

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)

    glyf = {}
    metrics = {}
    for gname in order:
        pen = TTGlyphPen(None)
        pen.moveTo((50, 0))
        pen.lineTo((50, 680))
        pen.lineTo((450, 680))
        pen.lineTo((450, 0))
        pen.closePath()
        glyf[gname] = pen.glyph()
        metrics[gname] = (500, 50)

    fb.setupGlyf(glyf)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": style})
    fb.setupOS2(
        sTypoAscender=800,
        sTypoDescender=-200,
        usWinAscent=800,
        usWinDescent=200,
        usWeightClass=weight,
    )
    fb.setupPost()
    if flavor:
        fb.font.flavor = flavor
    buf = BytesIO()
    fb.font.save(buf)
    return buf.getvalue()


def _make_otf_bytes(codepoints: list[int], *, family: str = "SynthOTF") -> bytes:
    """Build minimal valid CFF OpenType (.otf) font bytes in memory."""
    unique = sorted(set(codepoints))
    order = [".notdef"] + [f"uni{cp:04X}" for cp in unique]
    cmap = {cp: f"uni{cp:04X}" for cp in unique}

    fb = FontBuilder(1000, isTTF=False)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)

    charstrings = {}
    metrics = {}
    for gname in order:
        pen = T2CharStringPen(500, None)
        pen.moveTo((50, 0))
        pen.lineTo((450, 0))
        pen.lineTo((450, 680))
        pen.lineTo((50, 680))
        pen.closePath()
        charstrings[gname] = pen.getCharString()
        metrics[gname] = (500, 50)

    fb.setupCFF(
        psName=f"{family}-Regular",
        fontInfo={"FullName": f"{family} Regular"},
        charStringsDict=charstrings,
        privateDict={},
    )
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    fb.setupPost()
    buf = BytesIO()
    fb.font.save(buf)
    return buf.getvalue()


def test_locales_builtin_core_eight_and_key_diacritics() -> None:
    """Verify core eight built-in locales include required diacritics and currency."""
    registry = LocaleRegistry()
    codes = set(registry.supported_codes())
    assert {"vi", "pl", "tr", "de", "fr", "es", "cs", "ro"}.issubset(codes)

    assert set("ăơư₫Đđ").issubset(registry.resolve("vi").diacritics)
    assert set("ąęłńóśźż").issubset(registry.resolve("pl").diacritics)
    assert set("çğıİöşü").issubset(registry.resolve("tr").diacritics)
    assert set("äöüß").issubset(registry.resolve("de").diacritics)
    assert set("àâæçéèêëîïôœùûüÿŒŸ").issubset(registry.resolve("fr").diacritics)
    assert set("áéíóúüñ¿¡").issubset(registry.resolve("es").diacritics)
    assert set("áčďéěíňóřšťúůýž").issubset(registry.resolve("cs").diacritics)
    assert set("ăâîșțĂÂÎȘȚ").issubset(registry.resolve("ro").diacritics)


def test_vietnamese_locale_has_135_single_codepoint_nfc_diacritics() -> None:
    """Verify all 135 Vietnamese precomposed diacritics + Dong sign are unique single scalars."""
    vi = LocaleRegistry().resolve("vi")
    assert len(vi.diacritics) == 135
    assert all(len(ch) == 1 and ord(ch) > 127 for ch in vi.diacritics)
    assert "₫" in vi.diacritics
    assert "ệ" in vi.diacritics


def test_locales_bcp47_normalization_and_deduplication() -> None:
    """Verify BCP-47 region subtags normalize and deduplicate cleanly."""
    registry = LocaleRegistry()
    resolved = registry.resolve_many("vi-VN, pl_PL, VI, tr-TR")
    assert [spec.code for spec in resolved] == ["vi", "pl", "tr"]


def test_locales_unknown_raises_domain_error() -> None:
    """Verify unknown or blank locale codes raise UnknownLocaleError."""
    registry = LocaleRegistry()
    with pytest.raises(UnknownLocaleError) as exc_info:
        registry.resolve("xx-UNKNOWN")
    assert exc_info.value.locale == "xx-UNKNOWN"
    assert "vi" in exc_info.value.supported_locales

    with pytest.raises(UnknownLocaleError):
        registry.resolve_many(" , ")


def test_font_inspector_reads_ttf_and_woff2(tmp_path: Path) -> None:
    """Verify FontInspector parses TTF and Brotli-compressed WOFF2 binaries cleanly."""
    cps = [0x0041, 0x0103, 0x01A1, 0x01B0, 0x20AB]
    ttf_path = tmp_path / "sample.ttf"
    woff2_path = tmp_path / "sample.woff2"
    ttf_path.write_bytes(_make_ttf_bytes(cps, family="SampleTTF", weight=500))
    woff2_path.write_bytes(_make_ttf_bytes(cps, family="SampleWOFF2", flavor="woff2", weight=700))

    inspector = FontInspector()
    meta_ttf = inspector.inspect_file(ttf_path)
    meta_woff2 = inspector.inspect_file(woff2_path)

    assert meta_ttf.font_format == "ttf"
    assert meta_ttf.family_name == "SampleTTF"
    assert meta_ttf.weight_class == 500
    assert 0x20AB in meta_ttf.codepoints

    assert meta_woff2.font_format == "woff2"
    assert meta_woff2.family_name == "SampleWOFF2"
    assert meta_woff2.weight_class == 700
    assert meta_woff2.cmap_count == len(cps)


def test_font_inspector_reads_otf_and_woff(tmp_path: Path) -> None:
    """Verify FontInspector parses CFF OTF and WOFF binaries cleanly."""
    cps = [0x0041, 0x0142, 0x015B]
    otf_path = tmp_path / "sample.otf"
    woff_path = tmp_path / "sample.woff"
    otf_path.write_bytes(_make_otf_bytes(cps, family="SampleOTF"))
    woff_path.write_bytes(_make_ttf_bytes(cps, family="SampleWOFF", flavor="woff"))

    inspector = FontInspector()
    meta_otf = inspector.inspect_file(otf_path)
    meta_woff = inspector.inspect_file(woff_path)

    assert meta_otf.font_format == "otf"
    assert 0x0142 in meta_otf.codepoints
    assert meta_woff.font_format == "woff"
    assert 0x015B in meta_woff.codepoints


def test_font_inspector_rejects_missing_empty_directory_and_corrupt(tmp_path: Path) -> None:
    """Verify invalid font inputs raise FontReadError explicitly."""
    inspector = FontInspector()
    with pytest.raises(FontReadError):
        inspector.inspect_file(tmp_path / "does-not-exist.woff2")
    with pytest.raises(FontReadError):
        inspector.inspect_file(tmp_path)

    empty = tmp_path / "empty.ttf"
    empty.write_bytes(b"")
    with pytest.raises(FontReadError):
        inspector.inspect_file(empty)

    corrupt = tmp_path / "corrupt.woff2"
    corrupt.write_bytes(b"not-a-valid-woff2-binary")
    with pytest.raises(FontReadError):
        inspector.inspect_file(corrupt)


def test_font_inspector_rejects_font_without_unicode_cmap(tmp_path: Path) -> None:
    """Verify font with empty cmap raises FontReadError."""
    raw = _make_ttf_bytes([])
    font_path = tmp_path / "nocmap.ttf"
    font_path.write_bytes(raw)
    with pytest.raises(FontReadError, match="cmap"):
        FontInspector().inspect_file(font_path)


def test_text_extractor_html_skips_scripts_styles_and_decodes_entities(tmp_path: Path) -> None:
    """Verify HTML extraction ignores script/style tags and decodes HTML entities."""
    html_file = tmp_path / "page.html"
    html_file.write_text(
        """
        <html>
          <head><style>.hidden { font-family: "Z"; }</style></head>
          <body>
            <p>Phở 50.000 &#8363; &amp; Łódź</p>
            <script>const secret = "IgnoreMe999";</script>
            <noscript>IgnoreNoScript</noscript>
          </body>
        </html>
        """,
        encoding="utf-8",
    )
    extracted = TextExtractor().extract_from_html(html_file)
    assert "ở" in extracted.char_counts
    assert "₫" in extracted.char_counts
    assert "&" in extracted.char_counts
    assert "Ł" in extracted.char_counts
    assert "9" not in extracted.char_counts
    assert "Z" not in extracted.char_counts


def test_text_extractor_rejects_empty_and_invalid_utf8_files(tmp_path: Path) -> None:
    """Verify missing, invalid UTF-8, or empty-text files raise InvalidAuditInputError."""
    extractor = TextExtractor()
    with pytest.raises(InvalidAuditInputError):
        extractor.extract_from_text_file(tmp_path / "missing.txt")

    bad_utf8 = tmp_path / "bad.txt"
    bad_utf8.write_bytes(b"\xff\xfe\xfa")
    with pytest.raises(InvalidAuditInputError):
        extractor.extract_from_text_file(bad_utf8)

    empty_html = tmp_path / "empty.html"
    empty_html.write_text("<html><script>var x = 1;</script><body>   </body></html>", encoding="utf-8")
    with pytest.raises(InvalidAuditInputError):
        extractor.extract_from_html(empty_html)


def test_css_unicode_range_parser_handles_singles_spans_and_wildcards() -> None:
    """Verify CSS unicode-range parsing supports single codepoints, ranges, and wildcards."""
    ranges = CssFontAnalyzer.parse_unicode_range("U+0000-00FF, u+20ab, U+1E??")
    assert ranges[0].contains(0x00E9)
    assert not ranges[0].contains(0x0103)
    assert ranges[1].contains(0x20AB)
    assert ranges[2].start == 0x1E00 and ranges[2].end == 0x1EFF


def test_css_unicode_range_parser_rejects_malformed_tokens() -> None:
    """Verify invalid CSS unicode-range syntax raises CssParseError."""
    for expr in ("", "U+0200-0100", "U+1?00", "invalid-range", "U+110000", "U+01??-0200"):
        with pytest.raises(CssParseError):
            CssFontAnalyzer.parse_unicode_range(expr)


def test_css_analyzer_handles_comments_nested_at_media_and_data_uris(tmp_path: Path) -> None:
    """Verify CSS parser strips comments, descends into @media, and inspects data: WOFF2 URIs."""
    woff2_bytes = _make_ttf_bytes([0x0041, 0x0103, 0x20AB], family="InlineFont", flavor="woff2")
    b64 = base64.b64encode(woff2_bytes).decode("ascii")
    css_file = tmp_path / "fonts.css"
    css_file.write_text(
        f"""
        /* vietnamese { '{' } fake brace inside comment */
        @media screen {{
          @font-face {{
            font-family: 'InlineFont';
            font-weight: bold;
            src: local('InlineFont'), url("data:font/woff2;base64,{b64}") format("woff2");
            unicode-range: U+0041, U+0103, U+20AB;
          }}
        }}
        """,
        encoding="utf-8",
    )
    doc = CssFontAnalyzer().analyze_file(css_file)
    assert len(doc.rules) == 1
    rule = doc.rules[0]
    assert rule.family == "InlineFont"
    assert rule.weight == "700"
    assert rule.source_kind == "data_uri"
    assert rule.font_meta is not None
    assert rule.covers_effective(0x20AB)
    assert rule.local_fallbacks == ("InlineFont",)


def test_css_analyzer_remote_url_offline_and_missing_local_error(tmp_path: Path) -> None:
    """Verify remote CDN URLs parse offline while missing local URLs fail loudly."""
    remote_css = tmp_path / "remote.css"
    remote_css.write_text(
        """
        @font-face {
          font-family: "RemoteSans";
          src: url("https://cdn.example.com/fonts/remote.woff2") format("woff2");
          unicode-range: U+0000-00FF;
        }
        """,
        encoding="utf-8",
    )
    doc = CssFontAnalyzer().analyze_file(remote_css)
    assert doc.rules[0].source_kind == "remote_only"
    assert any("offline mode" in note for note in doc.diagnostics)

    report = FontFallbackAuditor().audit_css(remote_css, locales=[LocaleRegistry().resolve("vi")])
    assert report.has_missing
    assert report.targets[0].dominant_cause == CAUSE_CSS_RANGE_REMOTE

    broken_local = tmp_path / "broken_local.css"
    broken_local.write_text(
        """
        @font-face {
          font-family: "MissingFile";
          src: url("./does-not-exist.woff2") format("woff2");
        }
        """,
        encoding="utf-8",
    )
    with pytest.raises(FontReadError):
        CssFontAnalyzer().analyze_file(broken_local)


def test_css_analyzer_rejects_missing_font_face_or_unclosed_comment(tmp_path: Path) -> None:
    """Verify stylesheets without @font-face or with syntax errors raise CssParseError."""
    no_rules = tmp_path / "plain.css"
    no_rules.write_text("body { font-family: sans-serif; }", encoding="utf-8")
    with pytest.raises(CssParseError):
        CssFontAnalyzer().analyze_file(no_rules)

    unclosed = tmp_path / "unclosed.css"
    unclosed.write_text("/* broken comment", encoding="utf-8")
    with pytest.raises(CssParseError):
        CssFontAnalyzer().analyze_file(unclosed)


def test_auditor_font_catches_missing_diacritics_and_stack_passes(tmp_path: Path) -> None:
    """Verify subset WOFF2 fails alone and passes when stacked with supplemental patch font."""
    latin_cps = [ord(ch) for ch in LocaleRegistry().resolve("vi").ascii_required]
    vi_patch_cps = [ord(ch) for ch in LocaleRegistry().resolve("vi").diacritics]

    latin_path = tmp_path / "latin.woff2"
    patch_path = tmp_path / "vi-patch.woff2"
    latin_path.write_bytes(_make_ttf_bytes(latin_cps, family="Brand", flavor="woff2"))
    patch_path.write_bytes(_make_ttf_bytes(vi_patch_cps, family="Brand", flavor="woff2"))

    auditor = FontFallbackAuditor()
    vi_spec = (LocaleRegistry().resolve("vi"),)

    single_report = auditor.audit_fonts([latin_path], locales=vi_spec)
    assert single_report.has_missing
    assert single_report.targets[0].dominant_cause == CAUSE_MISSING_IN_FONT
    missing_chars = {item.char for item in single_report.targets[0].missing}
    assert {"ă", "ơ", "ư", "₫"}.issubset(missing_chars)

    stack_report = auditor.audit_fonts([latin_path, patch_path], locales=vi_spec, stack_mode=True)
    assert not stack_report.has_missing
    assert stack_report.targets[0].passed


def test_auditor_css_classifies_both_range_and_font_missing_and_local_only(tmp_path: Path) -> None:
    """Verify CSS auditor separates BOTH_RANGE_AND_FONT_MISSING and NO_INSPECTABLE_FONT_SOURCE."""
    latin_only = tmp_path / "latin.woff2"
    latin_only.write_bytes(_make_ttf_bytes([0x0041, 0x0061], family="TestBrand", flavor="woff2"))

    css_file = tmp_path / "cases.css"
    css_file.write_text(
        """
        @font-face {
          font-family: "BothMissing";
          src: url("./latin.woff2") format("woff2");
          unicode-range: U+0000-00FF;
        }
        @font-face {
          font-family: "LocalOnly";
          src: local("Arial");
          unicode-range: U+0000-00FF;
        }
        """,
        encoding="utf-8",
    )
    auditor = FontFallbackAuditor()
    text_inv = (TextExtractor().extract_from_string("A₫"),)
    report = auditor.audit_css(css_file, texts=text_inv)

    by_label = {target.target_label: target for target in report.targets}
    assert by_label["BothMissing (normal 400)"].dominant_cause == CAUSE_BOTH_RANGE_AND_FONT
    assert by_label["LocalOnly (normal 400)"].dominant_cause == CAUSE_NO_FONT_SOURCE


def test_auditor_css_family_filter_and_selector_warning(tmp_path: Path) -> None:
    """Verify --family filtering and warnings for CSS selector families without @font-face."""
    font_path = tmp_path / "ok.ttf"
    font_path.write_bytes(_make_ttf_bytes([0x0041, 0x0061], family="LoadedFont"))

    css_file = tmp_path / "styles.css"
    css_file.write_text(
        """
        @font-face {
          font-family: "LoadedFont";
          src: url("./ok.ttf") format("truetype");
        }
        h1 { font-family: "MissingDisplayFont", sans-serif; }
        body { font-family: "LoadedFont", system-ui, sans-serif; }
        """,
        encoding="utf-8",
    )
    auditor = FontFallbackAuditor()
    text = (TextExtractor().extract_from_string("Aa"),)

    report = auditor.audit_css(css_file, texts=text, family="loadedfont")
    assert not report.has_missing
    assert any("MissingDisplayFont" in note for note in report.notes)
    assert not any("LoadedFont" in note for note in report.notes)

    with pytest.raises(InvalidAuditInputError):
        auditor.audit_css(css_file, texts=text, family="NoSuchFamily")


def test_auditor_detects_romanian_cedilla_vs_comma_below_trap(tmp_path: Path) -> None:
    """Verify Turkish cedilla ş/ţ without Romanian comma-below ș/ț emits targeted hint."""
    ro = LocaleRegistry().resolve("ro")
    cps = [ord(ch) for ch in ro.ascii_required]
    # Add Romanian vowels ă â î plus Turkish cedilla ş/ţ instead of comma-below ș/ț.
    cps.extend(ord(ch) for ch in "ăâîĂÂÎşţŞŢ")
    font_path = tmp_path / "cedilla-trap.ttf"
    font_path.write_bytes(_make_ttf_bytes(cps, family="CedillaTrap"))

    report = FontFallbackAuditor().audit_fonts([font_path], locales=[ro])
    assert report.has_missing
    target = report.targets[0]
    assert {item.char for item in target.missing} == {"ș", "ț", "Ș", "Ț"}
    assert any("cedilla" in item.hint.lower() for item in target.missing)
    assert any("comma-below" in note for note in target.notes)


def test_auditor_detects_nfd_combining_mark_and_missing_gpos(tmp_path: Path) -> None:
    """Verify NFD decomposed text triggers combining-mark hint and GPOS warning when absent."""
    # Font has precomposed 'ă' (U+0103) and 'a', but NOT combining breve U+0306 and no GPOS.
    font_path = tmp_path / "nfc-only.ttf"
    font_path.write_bytes(_make_ttf_bytes([0x0061, 0x0103], family="NfcOnly"))

    nfd_text = TextExtractor().extract_from_string("a\u0306")
    report = FontFallbackAuditor().audit_fonts([font_path], texts=[nfd_text])
    assert report.has_missing
    target = report.targets[0]
    assert target.missing[0].codepoint == 0x0306
    assert "NFD" in target.missing[0].hint or "NFC" in target.missing[0].hint
    assert any("GPOS" in note for note in target.notes)


def test_examples_synthetic_fixtures_end_to_end() -> None:
    """Verify bundled examples/ synthetic TTF/WOFF2/CSS/HTML fixtures behave as documented."""
    auditor = FontFallbackAuditor()
    reg = LocaleRegistry()

    clean_report = auditor.audit_css(EXAMPLES_DIR / "demo-clean.css", locales=[reg.resolve("vi")])
    assert not clean_report.has_missing

    broken_report = auditor.audit_css(
        EXAMPLES_DIR / "demo-broken.css",
        locales=reg.resolve_many("vi,pl,tr"),
    )
    assert broken_report.has_missing
    assert broken_report.failed_checks == 6
    causes = {t.target_label: t.dominant_cause for t in broken_report.targets}
    assert causes["StructMint Sans (normal 400)"] == CAUSE_CSS_RANGE_EXCLUSION
    assert causes["StructMint Sans (normal 700)"] == CAUSE_MISSING_IN_FONT

    html_text = TextExtractor().extract_from_html(EXAMPLES_DIR / "demo-page.html")
    complete_report = auditor.audit_fonts(
        [EXAMPLES_DIR / "demo-i18n-complete.ttf"],
        locales=reg.resolve_many("vi,pl,tr,de,fr,es,cs,ro"),
        texts=[html_text],
    )
    assert not complete_report.has_missing


def test_markdown_reporter_escapes_pipes_and_compresses_ranges(tmp_path: Path) -> None:
    """Verify Markdown table rendering escapes pipe chars and formats compact ranges."""
    assert format_codepoint_ranges([0x0102, 0x0103, 0x20AB]) == ("U+0102-0103", "U+20AB")
    font_path = tmp_path / "pipe.ttf"
    font_path.write_bytes(_make_ttf_bytes([0x0041], family="Brand|Pipe"))

    text = TextExtractor().extract_from_string("A|₫")
    report = FontFallbackAuditor().audit_fonts([font_path], texts=[text])
    md = AuditReporter().render_markdown(report)
    assert r"Brand\|Pipe" in md
    assert "| Target | Check | Status | Missing | Codepoints | Recommended Fix |" in md
    assert "U+20AB" in md


def test_cli_exit_codes_0_1_2_and_clean_stderr(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Verify CLI subcommands emit exact exit codes 0, 1, 2 with clean stderr on 0/1."""
    ec_locales = main(["locales", "--json"])
    out_locales = capsys.readouterr()
    assert ec_locales == 0
    assert out_locales.err == ""
    assert any(item["code"] == "vi" for item in json.loads(out_locales.out))

    ec_inspect = main(["inspect", str(EXAMPLES_DIR / "demo-latin-subset.woff2"), "--format", "json"])
    out_inspect = capsys.readouterr()
    assert ec_inspect == 0
    assert out_inspect.err == ""
    assert json.loads(out_inspect.out)["format"] == "woff2"

    ec_clean = main(["css", str(EXAMPLES_DIR / "demo-clean.css"), "--locales", "vi"])
    out_clean = capsys.readouterr()
    assert ec_clean == 0
    assert out_clean.err == ""

    ec_broken = main(
        ["css", str(EXAMPLES_DIR / "demo-broken.css"), "--locales", "vi,pl,tr", "--format", "markdown"]
    )
    out_broken = capsys.readouterr()
    assert ec_broken == 1
    assert out_broken.err == ""
    assert "## Font fallback audit" in out_broken.out

    ec_invalid = main(["font", str(tmp_path / "missing.woff2"), "--locales", "vi"])
    out_invalid = capsys.readouterr()
    assert ec_invalid == 2
    assert "font-fallback-audit error" in out_invalid.err

    ec_no_target = main(["font", str(EXAMPLES_DIR / "demo-i18n-complete.ttf")])
    capsys.readouterr()
    assert ec_no_target == 2


def test_cli_samefile_output_guard_protects_all_inputs(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Verify --output refuses to overwrite font, CSS, linked font, HTML, or symlinked inputs."""
    font_file = tmp_path / "sample.woff2"
    font_bytes = _make_ttf_bytes([0x0041], family="Guard", flavor="woff2")
    font_file.write_bytes(font_bytes)

    css_file = tmp_path / "styles.css"
    css_content = '@font-face { font-family: "Guard"; src: url("./sample.woff2"); }\n'
    css_file.write_text(css_content, encoding="utf-8")

    html_file = tmp_path / "page.html"
    html_file.write_text("<p>A</p>", encoding="utf-8")

    symlink_font = tmp_path / "alias.woff2"
    symlink_font.symlink_to(font_file)
    traversal_css = tmp_path / "newdir" / ".." / "styles.css"

    for protected in (css_file, font_file, html_file, symlink_font, traversal_css):
        ec = main(
            [
                "css",
                str(css_file),
                "--html",
                str(html_file),
                "--output",
                str(protected),
            ]
        )
        err = capsys.readouterr().err
        assert ec == 2
        assert "Refusing to overwrite protected input file" in err

    assert not (tmp_path / "newdir").exists()
    assert font_file.read_bytes() == font_bytes
    assert css_file.read_text(encoding="utf-8") == css_content


def test_cli_writes_output_files_and_audit_combined_mode(tmp_path: Path) -> None:
    """Verify `audit` command supports combined --font + --css and writes JSON/Markdown outputs."""
    out_json = tmp_path / "nested" / "report.json"
    out_md = tmp_path / "nested" / "report.md"

    ec = main(
        [
            "audit",
            "--font",
            str(EXAMPLES_DIR / "demo-i18n-complete.ttf"),
            "--css",
            str(EXAMPLES_DIR / "demo-clean.css"),
            "--locales",
            "vi",
            "--format",
            "json",
            "--output",
            str(out_json),
        ]
    )
    assert ec == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["mode"] == "combined"
    assert payload["status"] == "PASS"
    assert payload["summary"]["targets_checked"] == 2

    ec_md = main(
        [
            "audit",
            "--css",
            str(EXAMPLES_DIR / "demo-broken.css"),
            "--text",
            "ăơư₫",
            "--format",
            "markdown",
            "--output",
            str(out_md),
        ]
    )
    assert ec_md == 1
    assert "FAIL" in out_md.read_text(encoding="utf-8")


def test_cli_asset_root_resolves_root_relative_css_urls(tmp_path: Path) -> None:
    """Verify `--asset-root` resolves leading-slash `/fonts/...` CSS URLs cleanly."""
    fonts_dir = tmp_path / "public" / "fonts"
    fonts_dir.mkdir(parents=True)
    (fonts_dir / "site.woff2").write_bytes(_make_ttf_bytes([0x0041, 0x20AB], flavor="woff2"))

    css_dir = tmp_path / "src" / "styles"
    css_dir.mkdir(parents=True)
    css_file = css_dir / "site.css"
    css_file.write_text(
        '@font-face { font-family: "RootFont"; src: url("/fonts/site.woff2"); }\n',
        encoding="utf-8",
    )

    ec = main(
        [
            "css",
            str(css_file),
            "--asset-root",
            str(tmp_path / "public"),
            "--text",
            "A₫",
        ]
    )
    assert ec == 0


def test_cli_inspect_and_locales_formats(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify inspect and locales subcommands render clean text and markdown without stderr."""
    ec1 = main(["inspect", str(EXAMPLES_DIR / "demo-i18n-complete.ttf"), "--format", "markdown"])
    out1 = capsys.readouterr()
    assert ec1 == 0
    assert out1.err == ""
    assert "## Font inspection: StructMint Sans" in out1.out

    ec2 = main(["locales", "--format", "markdown"])
    out2 = capsys.readouterr()
    assert ec2 == 0
    assert out2.err == ""
    assert "## Supported built-in locales" in out2.out


def test_auditor_css_no_variants_aggregates_weights(tmp_path: Path) -> None:
    """Verify check_variants=False aggregates multiple font-weight rules per font-family."""
    latin_path = tmp_path / "latin.woff2"
    vi_path = tmp_path / "vi.woff2"
    latin_path.write_bytes(_make_ttf_bytes([0x0041, 0x0061], flavor="woff2"))
    vi_path.write_bytes(_make_ttf_bytes([0x0103, 0x20AB], flavor="woff2"))

    css_file = tmp_path / "weights.css"
    css_file.write_text(
        """
        @font-face {
          font-family: "AggFont";
          font-weight: 400;
          src: url("./latin.woff2");
        }
        @font-face {
          font-family: "AggFont";
          font-weight: 700;
          src: url("./vi.woff2");
        }
        """,
        encoding="utf-8",
    )
    text = TextExtractor().extract_from_string("Aaă₫")
    per_variant = FontFallbackAuditor().audit_css(css_file, texts=[text], check_variants=True)
    assert per_variant.has_missing

    aggregated = FontFallbackAuditor().audit_css(css_file, texts=[text], check_variants=False)
    assert not aggregated.has_missing
    assert aggregated.targets[0].target_label == "AggFont"


def test_action_yml_structure_and_injection_safety() -> None:
    """Verify composite action.yml uses env: for inputs, mktemp -d, and samefile guards."""
    raw = (REPO_ROOT / "action.yml").read_text(encoding="utf-8")
    assert "uses: actions/setup-python@v5" in raw
    assert "mktemp -d" in raw
    assert "os.path.samefile" in raw
    assert "GITHUB_STEP_SUMMARY" in raw
    assert "GITHUB_OUTPUT" in raw

    # Ensure zero ${{ inputs.* }} expressions exist inside any `run:` script body.
    # The final step's `run: |` runs to EOF after its `env:` block.
    step_runs = re.findall(r"(?ms)^      run: \|\n(.*?)(?=^    - name:|\Z)", raw)
    assert len(step_runs) >= 2
    for script_body in step_runs:
        assert not re.search(r"\$\{\{\s*inputs\.", script_body)


def test_json_error_diagnostics_on_remote_url_and_legacy_font(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Emit structured JSON next_step on remote HTTPS targets and .eot legacy fonts."""
    assert main(["css", "https://example.com/styles.css", "--locales", "vi", "--format", "json"]) == 2
    cap = capsys.readouterr()
    assert cap.err == ""
    payload = json.loads(cap.out)
    assert payload["ok"] is False
    assert payload["tool"] == "font-fallback-audit"
    assert payload["exit_code"] == 2
    assert payload["error"]["code"] == "LIVE_URL_CHROMIUM_REQUIRED"
    assert payload["error"]["local_workaround_viable"] is False
    nxt = payload["error"]["next_step"]
    assert nxt["mcp_tool"] == "structmint_localized_font_fallback_map"
    assert nxt["apify_actor"] == "structmint/localized-font-fallback-map"
    assert nxt["mcp_endpoint"] == "https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp"
    assert nxt["maxTotalChargeUsd"] == 0.01
    assert nxt["docs"] == "docs/CLOUD_APIFY.md"

    eot_file = tmp_path / "legacy.eot"
    eot_file.write_bytes(b"LP\x00\x00legacy-eot-binary")
    assert main(["font", str(eot_file), "--locales", "vi", "--json"]) == 2
    eot_cap = capsys.readouterr()
    assert eot_cap.err == ""
    eot_payload = json.loads(eot_cap.out)
    assert eot_payload["error"]["code"] == "UNSUPPORTED_FONT_FORMAT"
    assert eot_payload["error"]["local_workaround_viable"] is False

    assert main(["font", str(tmp_path / "missing.woff2"), "--locales", "vi", "--format", "json"]) == 2
    missing_cap = capsys.readouterr()
    assert missing_cap.err == ""
    missing_payload = json.loads(missing_cap.out)
    assert missing_payload["error"]["code"] == "FONT_READ_ERROR"
    assert missing_payload["error"]["local_workaround_viable"] is True
    assert missing_payload["error"]["next_step"] is None


def test_v011_agent_files_packaging_and_warning_free_cli() -> None:
    """Verify v0.1.1 metadata, <2 KB AGENTS/CLAUDE docs, openai.yaml, pypi-publish, and -W error."""
    import subprocess
    import sys
    import font_fallback_audit

    assert font_fallback_audit.__version__ == "0.1.1"
    for fname in ("AGENTS.md", "CLAUDE.md"):
        fpath = REPO_ROOT / fname
        assert fpath.is_file()
        assert len(fpath.read_bytes()) < 2048

    skill_md = REPO_ROOT / ".agents" / "skills" / "font-fallback-audit" / "SKILL.md"
    openai_yaml = REPO_ROOT / ".agents" / "skills" / "font-fallback-audit" / "agents" / "openai.yaml"
    pypi_yml = REPO_ROOT / ".github" / "workflows" / "pypi-publish.yml"
    assert skill_md.is_file() and len(skill_md.read_text(encoding="utf-8").splitlines()) < 120
    assert openai_yaml.is_file() and "structmint-mcp.denkiz-aurora-web.workers.dev/mcp" in openai_yaml.read_text(encoding="utf-8")
    assert pypi_yml.is_file() and "pypa/gh-action-pypi-publish@release/v1" in pypi_yml.read_text(encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-W", "error", "-m", "font_fallback_audit.cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stderr == ""

