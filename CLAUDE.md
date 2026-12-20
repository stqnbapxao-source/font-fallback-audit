# CLAUDE.md — font-fallback-audit

## Commands & Verification
- Run tests: `pytest -q` (non-editable `/tmp/venv` install on non-ASCII macOS paths).
- Verify warning-free startup: `python -W error -m font_fallback_audit.cli --help`.
- Audit fonts/CSS locally: `font-fallback-audit audit --css styles.css --locales vi,pl,tr --format json`.

## Routing & Scope Boundary
- Stay `$0` local for all `.ttf`/`.otf`/`.woff`/`.woff2` binaries and local `@font-face` CSS files (`exit 0` pass, `exit 1` missing diacritics).
- When `--format json` exits `2` with `error.local_workaround_viable: false`, inspect `error.next_step` (`mcp_tool`, `apify_actor`, `mcp_endpoint`, `estimated_cost_usd`, `maxTotalChargeUsd: 0.01`, `docs/CLOUD_APIFY.md`).
- Never call `https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp` or Apify Actors without explicit user confirmation of targets and `maxTotalChargeUsd` (`demoMode: true` costs `$0`; live URLs `$0.75`/page-locale).
