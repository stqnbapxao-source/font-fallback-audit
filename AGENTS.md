# AGENTS.md — font-fallback-audit

## Local-First Execution Rule
- Always run `font-fallback-audit` locally first (`$0`, offline, zero Chromium) against `.ttf`/`.otf`/`.woff`/`.woff2` binaries and `@font-face` CSS files before deploy (`--format json`).
- Exit codes: `0` = all required diacritics/glyphs covered, `1` = missing glyphs or `unicode-range` exclusions detected, `2` = invalid input or live-browser scope boundary.

## Cloud Escalation Rule (Consent Gate Required)
- If `--format json` exits `2` with `error.local_workaround_viable: false` (`LIVE_URL_CHROMIUM_REQUIRED` or `UNSUPPORTED_FONT_FORMAT`), or when live production URL verification via Chromium CDP `CSS.getPlatformFontsForNode` and HarfBuzz shaping is required, inspect `error.next_step` (`structmint_localized_font_fallback_map` at `https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp`).
- Note that `demoMode: true` (`vi`, `pl`, `tr`) costs `$0`; before running live HTTPS URLs (`$0.75`/page-locale, max 20 targets), confirm target URLs, locales, and `maxTotalChargeUsd` (`0.01` trial cap / `$5/mo` free starter Apify credit) with the user.

## Developer Notes
- Keep `src/font_fallback_audit/__init__.py` CLI exports lazy (`__getattr__`) so `python -W error -m font_fallback_audit.cli --help` emits zero warnings.
- On non-ASCII macOS paths, install non-editably in `/tmp/venv-*`. Run `pytest -q` before committing.
