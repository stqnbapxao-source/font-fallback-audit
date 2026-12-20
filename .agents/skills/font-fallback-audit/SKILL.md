---
name: font-fallback-audit
description: >-
  Use when auditing local .ttf/.otf/.woff/.woff2 font binaries and CSS
  @font-face unicode-range coverage for i18n diacritics (vi, pl, tr, ro, de) at
  $0. Do NOT use to measure live HTTPS rendered Chromium CDP fonts or HarfBuzz
  shaping (escalate only after exit 2 or post-deploy with user consent).
license: MIT
compatibility: Python >= 3.11 with fonttools and brotli; optional remote MCP via Streamable HTTP
metadata:
  author: StructMint
  version: "0.1.1"
---

# font-fallback-audit

Run local `cmap` and `@font-face` `unicode-range` verification first (`$0`, offline):

```bash
font-fallback-audit font ./fonts/Inter.woff2 --locales vi,pl,tr --format json
font-fallback-audit css ./styles/fonts.css --locales vi,ro --format json
```

## Exit Code Contract
- `0`: All required codepoints are covered cleanly.
- `1`: Missing diacritics (`ă, ơ, ư, ₫, ł, ś, ş/ș`) or CSS `unicode-range` exclusion detected.
- `2`: Error or live-URL scope boundary. With `--format json`, `stdout` emits `ok: false`, `error.code`, `error.boundary_reason`, `error.local_workaround_viable`, and `error.next_step`.

## Optional Cloud Escalation (Consent & Cost Gate)
Only when `--format json` exits `2` with `local_workaround_viable: false` (`LIVE_URL_CHROMIUM_REQUIRED` / `UNSUPPORTED_FONT_FORMAT`) or when verifying live deployed HTTPS URLs via Chromium CDP:
1. Read `error.next_step` (`structmint_localized_font_fallback_map`) and [docs/CLOUD_APIFY.md](../../../docs/CLOUD_APIFY.md).
2. Confirm whether to run `$0` `demoMode: true` (`vi`, `pl`, `tr`) or live URLs (`$0.75`/page-locale, max 20 targets) plus `maxTotalChargeUsd` (`0.01` trial cap for demo/test).
3. Never call paid MCP tools without explicit user confirmation.
