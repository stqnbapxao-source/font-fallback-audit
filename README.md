# font-fallback-audit

**Catch silent missing-diacritic webfont fallback bugs (`ă, ơ, ư, ₫, ł, ś, ź, ğ, ş`) before they ship to production.**

Local MIT Python `>=3.11` CLI + GitHub Action that parses `.ttf`, `.otf`, `.woff`, and `.woff2` `cmap` tables (`fonttools` + `brotli`) and analyzes CSS `@font-face` `unicode-range` and `font-family` rules against built-in i18n locale character sets (`vi`, `pl`, `tr`, `de`, `fr`, `es`, `cs`, `ro`, `pt`, `hu`, `sk`, `it`) or your own HTML/text files — **with zero headless Chromium required**.

```bash
$ font-fallback-audit css examples/demo-broken.css --locales vi,pl,tr --format markdown
```

```markdown
## Font fallback audit

- status = FAIL (missing glyphs detected)
- targets_checked = 6
- targets_passed = 0
- targets_failed = 6
- missing_entries = 250
- unique_missing_codepoints = 125

| Target | Check | Status | Missing | Codepoints | Recommended Fix |
| --- | --- | --- | --- | --- | --- |
| StructMint Sans (normal 400) | vi | FAIL (CSS_UNICODE_RANGE_EXCLUSION) | 103 (ă, ơ, ư, ₫, Đ, đ, ả, ạ, ... +95 more) | U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169 (+4 more) | Widen @font-face unicode-range |
| StructMint Sans (normal 400) | pl | FAIL (CSS_UNICODE_RANGE_EXCLUSION) | 16 (ą, ć, ę, ł, ń, ś, ź, ż, ... +8 more) | U+0104-0107, U+0118-0119, U+0141-0144, U+015A-015B (+1 more) | Widen @font-face unicode-range |
| StructMint Sans (normal 400) | tr | FAIL (CSS_UNICODE_RANGE_EXCLUSION) | 6 (ğ, ı, ş, Ğ, İ, Ş) | U+011E-011F, U+0130-0131, U+015E-015F | Widen @font-face unicode-range |
| StructMint Sans (normal 700) | vi | FAIL (MISSING_GLYPH_IN_FONT_FILE) | 103 (ă, ơ, ư, ₫, Đ, đ, ả, ạ, ... +95 more) | U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169 (+4 more) | Rebuild font subset from full master (pyftsubset) |
| StructMint Sans (normal 700) | pl | FAIL (MISSING_GLYPH_IN_FONT_FILE) | 16 (ą, ć, ę, ł, ń, ś, ź, ż, ... +8 more) | U+0104-0107, U+0118-0119, U+0141-0144, U+015A-015B (+1 more) | Rebuild font subset from full master (pyftsubset) |
| StructMint Sans (normal 700) | tr | FAIL (MISSING_GLYPH_IN_FONT_FILE) | 6 (ğ, ı, ş, Ğ, İ, Ş) | U+011E-011F, U+0130-0131, U+015E-015F | Rebuild font subset from full master (pyftsubset) |
```

Notice the two real-world subsetting bugs exposed immediately on [`examples/demo-broken.css`](examples/demo-broken.css):
1. **CSS `unicode-range` truncation (`CSS_UNICODE_RANGE_EXCLUSION`)**: Weight `400` links [`demo-i18n-complete.ttf`](examples/demo-i18n-complete.ttf) (which actually contains all Vietnamese, Polish, and Turkish glyphs), yet `unicode-range: U+0000-00FF;` causes browsers to ignore those glyphs and fall back to system fonts.
2. **Over-aggressive WOFF2 binary subsetting (`MISSING_GLYPH_IN_FONT_FILE`)**: Weight `700` declares wide `unicode-range` spans, yet [`demo-latin-subset.woff2`](examples/demo-latin-subset.woff2) dropped `ă, ơ, ư, ₫, ł, ś, ź, ğ, ş` (and even subtle Vietnamese glyphs like `ĩ`/`ũ` at `U+0128-0129, U+0168-0169`).
3. **Split subset verification (`exit 0`)**: [`examples/demo-clean.css`](examples/demo-clean.css) pairs `demo-latin-subset.woff2` with [`demo-vi-patch.woff2`](examples/demo-vi-patch.woff2) and passes `vi` cleanly (`exit 0`).

---

## Quick Start (Zero Config)

Run directly with [`uvx`](https://docs.astral.sh/uv/guides/tools/) or `pip` (Python `>= 3.11`, zero network calls, zero telemetry):

```bash
# Audit local @font-face CSS + linked .ttf/.woff2 binaries against locales
uvx --from git+https://github.com/stqnbapxao-source/font-fallback-audit@v0.1.0 \
  font-fallback-audit css examples/demo-broken.css --locales vi,pl,tr --format markdown

# Audit a .woff2/.ttf/.otf font binary against an HTML page or inline text
uvx --from git+https://github.com/stqnbapxao-source/font-fallback-audit@v0.1.0 \
  font-fallback-audit font examples/demo-i18n-complete.ttf --html examples/demo-page.html

# Inspect a font binary's cmap count and full locale readiness matrix
uvx --from git+https://github.com/stqnbapxao-source/font-fallback-audit@v0.1.0 \
  font-fallback-audit inspect examples/demo-latin-subset.woff2
```

Or install locally:

```bash
pip install git+https://github.com/stqnbapxao-source/font-fallback-audit@v0.1.0
```

### Exit Codes & Domain Guarantees

| Exit Code | Meaning |
| :--- | :--- |
| `0` | All checked fonts/CSS rules cover 100% of requested locale or HTML/text characters (or `inspect`/`locales` succeeded) |
| `1` | Missing glyphs or `@font-face` `unicode-range` exclusions detected |
| `2` | Invalid arguments, unreadable/corrupted font binary, missing Unicode `cmap`, invalid CSS/`unicode-range`, unknown locale, or unsafe `--output` collision |

- **Exact CSS vs binary root-cause attribution**: Separates `CSS_UNICODE_RANGE_EXCLUSION` from `MISSING_GLYPH_IN_FONT_FILE`, `BOTH_RANGE_AND_FONT_MISSING`, and remote-only `CSS_UNICODE_RANGE_EXCLUDED_REMOTE`.
- **Domain traps detected automatically**: Flags Turkish cedilla `ş/ţ` (`U+015E-0163`) substituted for Romanian comma-below `ș/ț` (`U+0218-021B`), decomposed NFD combining-mark mismatches, missing `GPOS` tables, and CSS selector `font-family` declarations lacking `@font-face` rules.
- **Input overwrite protection**: Refuses `--output` or Action `report_path` writes that resolve to any audited input file via `os.path.samefile`.

---

## Use in GitHub Actions

Audit font assets and `@font-face` CSS on every PR and post a Markdown summary table to `$GITHUB_STEP_SUMMARY`:

```yaml
- name: Audit i18n webfont coverage
  id: font_audit
  uses: stqnbapxao-source/font-fallback-audit@v0.1.0
  with:
    css: dist/styles/fonts.css
    locales: vi,pl,tr,de,fr,es,cs,ro
    html: dist/index.html
    fail_on_missing: "true"
```

Outputs on `steps.font_audit.outputs`: `has_missing`, `missing_entries`, `unique_missing_codepoints`, `targets_checked`, `targets_failed`, `exit_code`.

---

## Local Scope & Optional Live Chromium Verification

`font-fallback-audit` checks local `.ttf`/`.otf`/`.woff`/`.woff2` binaries, inline `data:` font URIs, local `@font-face` CSS rules, and static UTF-8 HTML/text files offline without launching a browser. Remote `http(s)://` CSS font URLs are analyzed strictly at the `unicode-range` level without making network calls.

When you need live headless Chromium verification on public HTTPS URLs (`CSS.getPlatformFontsForNode` CDP inspection, HarfBuzz shaping checks, and live CSS repair verification), see [`docs/CLOUD_APIFY.md`](docs/CLOUD_APIFY.md) for optional integration with `structmint/localized-font-fallback-map` and the remote MCP gateway.

---

## Local Development & Verification

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

MIT Licensed — see [LICENSE](LICENSE).
