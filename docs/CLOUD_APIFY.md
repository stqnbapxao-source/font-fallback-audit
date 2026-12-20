# Optional Live Browser Cloud Verification (Apify + MCP)

`font-fallback-audit` is an **unrestricted MIT open-source tool**: local `.ttf`/`.otf`/`.woff`/`.woff2` `cmap` inspection, `@font-face` `unicode-range` & `font-family` CSS auditing, and HTML/text extraction run 100% offline with zero API keys, zero telemetry, and no artificial limits.

When your team needs live browser verification against rendered production pages (evaluating actual Chrome DevTools `CSS.getPlatformFontsForNode`, HarfBuzz decomposed-mark shaping, CORS/load errors, and live CSS repair verification), **StructMint** offers an optional hosted Apify Actor + Cloudflare MCP gateway under your own Apify account (**`$0/month` subscription**; Apify's free starter tier includes **`$5/month`** free usage credits):

---

## When to Stay Local vs Upgrade to Live Chromium CDP Verification

| Workflow Need | Stay Local (`font-fallback-audit`, MIT) | Optional Hosted Apify Actor (`structmint/*`, Caller Apify Token) | Transparent Pricing (Pay-Per-Event) |
| :--- | :--- | :--- | :--- |
| Pre-deploy CI checks on `.ttf`/`.otf`/`.woff2` binaries & local `@font-face` CSS | **Free forever (`$0`)** | Not needed for local build artifacts | `$0` local |
| Built-in 3-language live Chromium CDP demo (`vi`, `pl`, `tr`) | Out of scope (no headless Chromium) | [`structmint/localized-font-fallback-map`](https://apify.com/structmint/localized-font-fallback-map) (`demoMode: true`) | **`$0`** custom charge (`demoMode: true` presets cost `$0`) |
| Live public HTTPS page audit (`CSS.getPlatformFontsForNode` + HarfBuzz repair verification) | Out of scope (static offline CSS/binary check only) | [`structmint/localized-font-fallback-map`](https://apify.com/structmint/localized-font-fallback-map) (`demoMode: false`) | **`$0.75`** USD per successfully audited `(URL, locale)` pair (`page-locale-audited`); `$0` on preflight failure (`UNSUPPORTED_UNBILLED`); strict **1–20 target batch limit** (`maxPages <= 20`) |

### What the Hosted Actor Adds Beyond Static `cmap` + CSS Analysis
1. **Headless Chromium CDP `CSS.getPlatformFontsForNode`**: Measures which physical font families Chromium actually substituted on visible main-document text nodes (`RESOLVED_NO_FALLBACK`, `WEBFONT_LOAD_OR_CORS_FAILURE`, `WEIGHT_OR_STYLE_SYNTHESIS_FALLBACK`).
2. **HarfBuzz NFD/NFC Shaping Verification**: Probes decomposed combining marks and flags shaping failures (`COMBINING_MARK_SHAPING_FAILURE`).
3. **Automated Repair Verification (`verifyRepair: true`)**: Injects generated CSS `unicode-range` fixes into the temporary page and remeasures the original selectors without modifying your live site.
4. **Hard Batch Boundary**: Accepts `1–20` unique `(url, locale)` HTTPS pairs per run (`maxPages` max `20`; excess paid targets reject the batch with zero custom charge).

---

## Connect via Remote MCP

Discovery (`initialize`, `tools/list`, and the unauthenticated `$0` `structmint_catalog_preview` CSV tool) requires no token; invoking paid Actor tools uses your own `APIFY_TOKEN` with explicit `maxTotalChargeUsd` spend caps (configure client-side confirmation before spending credits):

```json
{
  "mcpServers": {
    "structmint": {
      "url": "https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_APIFY_TOKEN"
      }
    }
  }
}
```

- **Catalog & Benchmarks:** [StructMint Blue-Ocean Benchmarks & Live Playground](https://stqnbapxao-source.github.io/structmint-blue-ocean-benchmarks/)
- **Automation SDK & Workflows (MIT):** [`structmint-b2b-automation-kit`](https://github.com/stqnbapxao-source/structmint-b2b-automation-kit)
