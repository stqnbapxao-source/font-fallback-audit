"""CSS `@font-face` `unicode-range` and `font-family` analyzer with safe local asset resolution."""

from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path
from urllib.parse import unquote

from .font_inspector import FontInspector
from .models import (
    CssAuditDocument,
    CssFontFamilyDeclaration,
    CssParseError,
    FontFaceRule,
    FontMetadata,
    FontReadError,
    UnicodeRange,
)

_MAX_CSS_BYTES = 10 * 1024 * 1024
_MAX_DATA_URI_BYTES = 20 * 1024 * 1024
_FULL_UNICODE_RANGE = (UnicodeRange(0, 0x10FFFF),)
_RANGE_TOKEN_RE = re.compile(r"^[Uu]\+([0-9A-Fa-f?]{1,6})(?:-([0-9A-Fa-f]{1,6}))?$")
_URL_FN_RE = re.compile(r"""url\(\s*(?:'([^']*)'|"([^"]*)"|([^)]*))\s*\)""", re.IGNORECASE)
_LOCAL_FN_RE = re.compile(r"""local\(\s*(?:'([^']*)'|"([^"]*)"|([^)]*))\s*\)""", re.IGNORECASE)
_DATA_URI_RE = re.compile(
    r"^data:(?:font/[a-z0-9.+-]+|application/(?:font-[a-z0-9.+-]+|x-font-[a-z0-9.+-]+|vnd\.ms-fontobject|octet-stream))?(?:;[a-z0-9.=+-]+)*;base64,(.+)$",
    re.IGNORECASE | re.DOTALL,
)


def _split_top_level(text: str, separator: str) -> list[str]:
    """Split CSS text on `separator` only outside quotes and parentheses.

    Args:
        text: CSS declaration list or comma-separated value.
        separator: Single delimiter character such as `";"` or `","`.

    Returns:
        List of raw substrings between top-level delimiters.
    """
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    paren_depth = 0
    escaped = False

    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and quote is not None:
            buf.append(ch)
            escaped = True
            continue
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            continue
        if ch == "(":
            paren_depth += 1
            buf.append(ch)
            continue
        if ch == ")" and paren_depth > 0:
            paren_depth -= 1
            buf.append(ch)
            continue
        if ch == separator and paren_depth == 0:
            parts.append("".join(buf))
            buf.clear()
            continue
        buf.append(ch)

    if buf:
        parts.append("".join(buf))
    return parts


def _strip_quotes(value: str) -> str:
    """Remove matching outer single or double quotes from a CSS token.

    Args:
        value: Raw CSS property token or family name.

    Returns:
        Trimmed string with matching outer quotes stripped.
    """
    trimmed = value.strip()
    if len(trimmed) >= 2 and trimmed[0] == trimmed[-1] and trimmed[0] in {"'", '"'}:
        return trimmed[1:-1].strip()
    return trimmed


def _extract_css_tokens(css_text: str) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]]]:
    """Scan CSS respecting strings and comments to extract `@font-face` and selector blocks.

    Args:
        css_text: Raw CSS stylesheet text.

    Returns:
        Tuple of:
        - list of `(comment_hint, header, body)` for `@font-face` rules (including nested at-rules)
        - list of `(selector, body)` for style rules outside `@font-face`
    """
    cleaned, comments = _strip_comments_tracking_positions(css_text)
    font_faces: list[tuple[str, str, str]] = []
    style_blocks: list[tuple[str, str]] = []
    _collect_blocks(cleaned, comments, offset=0, font_faces=font_faces, style_blocks=style_blocks)
    return font_faces, style_blocks


def _strip_comments_tracking_positions(css_text: str) -> tuple[str, dict[int, str]]:
    """Replace CSS comments with spaces while recording comment text near upcoming rules.

    Args:
        css_text: Raw CSS text.

    Returns:
        Tuple of `(comment_stripped_css, {char_index_after_comment: comment_text})`.
    """
    out: list[str] = []
    comments: dict[int, str] = {}
    quote: str | None = None
    i = 0
    length = len(css_text)

    while i < length:
        ch = css_text[i]
        if quote is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < length:
                out.append(css_text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in {"'", '"'}:
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < length and css_text[i + 1] == "*":
            end = css_text.find("*/", i + 2)
            if end == -1:
                raise CssParseError("Unterminated CSS comment `/*`")
            hint = " ".join(css_text[i + 2 : end].split())
            span = end + 2 - i
            out.append(" " * span)
            if hint:
                comments[end + 2] = hint
            i = end + 2
            continue
        out.append(ch)
        i += 1

    return "".join(out), comments


def _collect_blocks(
    text: str,
    comments: dict[int, str],
    *,
    offset: int,
    font_faces: list[tuple[str, str, str]],
    style_blocks: list[tuple[str, str]],
) -> None:
    """Recursively walk top-level and nested CSS blocks (such as `@media` / `@supports`).

    Args:
        text: Comment-stripped CSS slice.
        comments: Map of character offsets to preceding comment hints.
        offset: Global character offset of `text` within the original stylesheet.
        font_faces: Output accumulator for `@font-face` blocks.
        style_blocks: Output accumulator for selector style blocks.
    """
    i = 0
    length = len(text)
    header_start = 0
    quote: str | None = None

    while i < length:
        ch = text[i]
        if quote is not None:
            if ch == "\\" and i + 1 < length:
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in {"'", '"'}:
            quote = ch
            i += 1
            continue
        if ch == ";" and quote is None:
            header_start = i + 1
            i += 1
            continue
        if ch == "{":
            header = " ".join(text[header_start:i].split())
            body_start = i + 1
            depth = 1
            j = body_start
            inner_quote: str | None = None
            while j < length and depth > 0:
                c = text[j]
                if inner_quote is not None:
                    if c == "\\" and j + 1 < length:
                        j += 2
                        continue
                    if c == inner_quote:
                        inner_quote = None
                    j += 1
                    continue
                if c in {"'", '"'}:
                    inner_quote = c
                    j += 1
                    continue
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                j += 1
            if depth != 0:
                raise CssParseError(f"Unclosed CSS block starting near {header!r}")

            body = text[body_start : j - 1]
            lowered = header.casefold()
            if lowered == "@font-face" or lowered.startswith("@font-face "):
                hint = _nearest_comment_hint(comments, offset + header_start, offset + i)
                font_faces.append((hint, header, body))
            elif lowered.startswith("@"):
                _collect_blocks(
                    body,
                    comments,
                    offset=offset + body_start,
                    font_faces=font_faces,
                    style_blocks=style_blocks,
                )
            elif header:
                style_blocks.append((header, body))

            header_start = j
            i = j
            continue
        i += 1


def _nearest_comment_hint(comments: dict[int, str], start: int, end: int) -> str:
    """Find the closest non-empty comment immediately preceding an `@font-face` rule.

    Args:
        comments: Mapping from post-comment character offset to normalized comment text.
        start: Start offset of the rule header candidate slice.
        end: Offset of the opening brace `{` for the `@font-face` rule.

    Returns:
        Nearest comment text within 80 characters prior to `start`, or empty string.
    """
    best_pos = -1
    best_hint = ""
    for pos, hint in comments.items():
        if pos <= end and pos >= start - 80 and pos > best_pos:
            best_pos = pos
            best_hint = hint
    return best_hint


class CssFontAnalyzer:
    """Parse CSS `@font-face` rules, `unicode-range` spans, `font-family` stacks, and linked fonts."""

    def __init__(self, font_inspector: FontInspector | None = None) -> None:
        """Initialize the CSS analyzer with a `FontInspector` dependency.

        Args:
            font_inspector: Optional custom `FontInspector` instance.
        """
        self._font_inspector = font_inspector or FontInspector()

    @staticmethod
    def parse_unicode_range(expr: str) -> tuple[UnicodeRange, ...]:
        """Parse a CSS `unicode-range` value into inclusive `UnicodeRange` objects.

        Args:
            expr: CSS `unicode-range` property value (e.g. `"U+0000-00FF, U+0102-0103, U+1E??"`).

        Returns:
            Tuple of validated `UnicodeRange` instances.

        Raises:
            CssParseError: If the expression is empty or contains invalid CSS range syntax.
        """
        tokens = [part.strip() for part in expr.split(",") if part.strip()]
        if not tokens:
            raise CssParseError(f"Empty CSS unicode-range declaration: {expr!r}")

        ranges: list[UnicodeRange] = []
        for token in tokens:
            match = _RANGE_TOKEN_RE.match(token)
            if not match:
                raise CssParseError(f"Invalid CSS unicode-range token: {token!r}")
            start_raw, end_raw = match.group(1), match.group(2)
            if "?" in start_raw:
                if end_raw is not None:
                    raise CssParseError(
                        f"Wildcard '?' cannot be combined with '-' in unicode-range: {token!r}"
                    )
                first_q = start_raw.index("?")
                if any(ch != "?" for ch in start_raw[first_q:]):
                    raise CssParseError(
                        f"Wildcard '?' must only trail hex digits in unicode-range: {token!r}"
                    )
                start_val = int(start_raw.replace("?", "0"), 16)
                end_val = int(start_raw.replace("?", "F"), 16)
                ranges.append(UnicodeRange(start_val, min(end_val, 0x10FFFF)))
                continue

            start_val = int(start_raw, 16)
            end_val = int(end_raw, 16) if end_raw is not None else start_val
            ranges.append(UnicodeRange(start_val, end_val))

        return tuple(ranges)

    def analyze_file(
        self,
        css_path: Path,
        *,
        asset_root: Path | None = None,
    ) -> CssAuditDocument:
        """Read and analyze a local CSS stylesheet containing `@font-face` declarations.

        Args:
            css_path: Filesystem path to a UTF-8 `.css` file.
            asset_root: Optional root directory used when `src: url(...)` uses `/...` root paths.

        Returns:
            `CssAuditDocument` containing parsed `@font-face` rules, inspected font metadata,
            selector `font-family` declarations, and non-fatal diagnostics.

        Raises:
            CssParseError: If the CSS file is missing, invalid UTF-8, exceeds size bounds,
                has syntax errors, or defines zero `@font-face` rules.
            FontReadError: If a referenced local or `data:` font binary is missing or corrupt.
        """
        try:
            if not css_path.exists():
                raise CssParseError(f"CSS file not found: {css_path}")
            if not css_path.is_file():
                raise CssParseError(f"CSS path is not a regular file: {css_path}")
            if css_path.stat().st_size > _MAX_CSS_BYTES:
                raise CssParseError(f"CSS file exceeds 10 MB limit: {css_path}")
            css_text = css_path.read_text(encoding="utf-8")
        except CssParseError:
            raise
        except (OSError, UnicodeDecodeError) as exc:
            raise CssParseError(f"Cannot read UTF-8 CSS file {css_path}: {exc}") from exc

        return self.analyze_text(
            css_text,
            base_dir=css_path.parent,
            source_label=str(css_path),
            asset_root=asset_root,
        )

    def analyze_text(
        self,
        css_text: str,
        *,
        base_dir: Path,
        source_label: str = "<inline.css>",
        asset_root: Path | None = None,
    ) -> CssAuditDocument:
        """Analyze raw CSS text against local font files relative to `base_dir`.

        Args:
            css_text: UTF-8 CSS stylesheet contents.
            base_dir: Directory relative to which relative `url(...)` assets resolve.
            source_label: Display label stored in the returned `CssAuditDocument`.
            asset_root: Optional root directory for leading-slash `/fonts/...` URLs.

        Returns:
            Parsed `CssAuditDocument`.

        Raises:
            CssParseError: On malformed CSS or when zero `@font-face` rules are present.
            FontReadError: When local or `data:` font assets cannot be loaded or parsed.
        """
        font_face_blocks, style_blocks = _extract_css_tokens(css_text)
        if not font_face_blocks:
            raise CssParseError(f"No @font-face rules found in CSS: {source_label}")

        diagnostics: list[str] = []
        rules: list[FontFaceRule] = []
        binary_cache: dict[Path, FontMetadata] = {}

        for index, (hint, _header, body) in enumerate(font_face_blocks, start=1):
            rule = self._parse_font_face_rule(
                index=index,
                hint=hint,
                body=body,
                base_dir=base_dir,
                asset_root=asset_root,
                binary_cache=binary_cache,
                diagnostics=diagnostics,
            )
            rules.append(rule)

        selector_decls = self._parse_selector_font_families(style_blocks)
        return CssAuditDocument(
            path=source_label,
            rules=tuple(rules),
            selector_declarations=tuple(selector_decls),
            diagnostics=tuple(dict.fromkeys(diagnostics)),
        )

    def _parse_font_face_rule(
        self,
        *,
        index: int,
        hint: str,
        body: str,
        base_dir: Path,
        asset_root: Path | None,
        binary_cache: dict[Path, FontMetadata],
        diagnostics: list[str],
    ) -> FontFaceRule:
        """Parse one `@font-face` declaration block and resolve its primary font binary.

        Args:
            index: One-based declaration index in stylesheet order.
            hint: Preceding CSS comment text if any.
            body: Raw declaration body between `{` and `}`.
            base_dir: Directory relative to which CSS `url(...)` paths resolve.
            asset_root: Optional root directory for leading-slash `/fonts/...` URLs.
            binary_cache: Cache of already-inspected local font binaries by resolved path.
            diagnostics: Mutable list collecting non-fatal stylesheet warnings.

        Returns:
            Parsed `FontFaceRule` with effective `unicode-range` and optional `FontMetadata`.

        Raises:
            CssParseError: If `font-family`, `src`, or `unicode-range` is missing or malformed.
            FontReadError: If a referenced local or `data:` font binary fails inspection.
        """
        props: dict[str, str] = {}
        for decl in _split_top_level(body, ";"):
            item = decl.strip()
            if not item or ":" not in item:
                continue
            prop, val = item.split(":", maxsplit=1)
            props[prop.strip().casefold()] = val.strip()

        raw_family = props.get("font-family", "")
        family = _strip_quotes(raw_family)
        if not family:
            raise CssParseError(f"@font-face rule #{index} is missing font-family")

        style = self._normalize_style(props.get("font-style", "normal"))
        weight = self._normalize_weight(props.get("font-weight", "400"))

        raw_range = props.get("unicode-range")
        unicode_ranges = (
            self.parse_unicode_range(raw_range) if raw_range is not None else _FULL_UNICODE_RANGE
        )

        raw_src = props.get("src", "")
        if not raw_src:
            raise CssParseError(f"@font-face rule #{index} ({family}) is missing src")

        candidates = tuple(part.strip() for part in _split_top_level(raw_src, ",") if part.strip())
        resolved_source, source_kind, font_meta, local_fallbacks = self._resolve_sources(
            rule_index=index,
            family=family,
            candidates=candidates,
            base_dir=base_dir,
            asset_root=asset_root,
            binary_cache=binary_cache,
            diagnostics=diagnostics,
        )

        return FontFaceRule(
            index=index,
            family=family,
            normalized_family=" ".join(family.casefold().split()),
            style=style,
            weight=weight,
            raw_sources=candidates,
            resolved_source=resolved_source,
            source_kind=source_kind,
            unicode_ranges=unicode_ranges,
            font_meta=font_meta,
            local_fallbacks=local_fallbacks,
            comment_hint=hint,
        )

    def _resolve_sources(
        self,
        *,
        rule_index: int,
        family: str,
        candidates: tuple[str, ...],
        base_dir: Path,
        asset_root: Path | None,
        binary_cache: dict[Path, FontMetadata],
        diagnostics: list[str],
    ) -> tuple[str | None, str, FontMetadata | None, tuple[str, ...]]:
        """Resolve local files, inline `data:` URIs, or remote URLs from `src:` candidates.

        Args:
            rule_index: One-based `@font-face` index for diagnostic reporting.
            family: Declared `font-family` name.
            candidates: Comma-split `src:` entries in priority order.
            base_dir: Stylesheet parent directory.
            asset_root: Optional root directory for leading-slash URLs.
            binary_cache: Cache of inspected local font binaries.
            diagnostics: Mutable list collecting non-fatal notices.

        Returns:
            Tuple of `(resolved_source, source_kind, font_meta, local_fallbacks)`.

        Raises:
            FontReadError: If local `url(...)` targets are missing or unreadable.
        """
        local_fallbacks: list[str] = []
        url_targets: list[str] = []

        for candidate in candidates:
            for match in _LOCAL_FN_RE.finditer(candidate):
                name = next((grp for grp in match.groups() if grp is not None), "").strip()
                if name:
                    local_fallbacks.append(_strip_quotes(name))
            for match in _URL_FN_RE.finditer(candidate):
                url = next((grp for grp in match.groups() if grp is not None), "").strip()
                if url:
                    url_targets.append(url)

        if not url_targets:
            diagnostics.append(
                f"@font-face #{rule_index} ({family}) defines only local() sources; no binary cmap inspected."
            )
            return None, "local_only", None, tuple(local_fallbacks)

        missing_local_paths: list[Path] = []
        remote_urls: list[str] = []

        for raw_url in url_targets:
            lowered = raw_url.casefold()
            if lowered.startswith("data:"):
                meta = self._inspect_data_uri(raw_url, family=family, rule_index=rule_index)
                return f"data-uri:#{rule_index}", "data_uri", meta, tuple(local_fallbacks)
            if lowered.startswith(("http://", "https://", "//")):
                remote_urls.append(raw_url)
                continue

            resolved = self._resolve_local_path(raw_url, base_dir=base_dir, asset_root=asset_root)
            if resolved.exists():
                meta = binary_cache.get(resolved)
                if meta is None:
                    meta = self._font_inspector.inspect_file(resolved)
                    binary_cache[resolved] = meta
                return str(resolved), "local", meta, tuple(local_fallbacks)
            missing_local_paths.append(resolved)

        if remote_urls and not missing_local_paths:
            diagnostics.append(
                f"@font-face #{rule_index} ({family}) uses remote URL {remote_urls[0]}; "
                "audited CSS unicode-range only (offline mode)."
            )
            return remote_urls[0], "remote_only", None, tuple(local_fallbacks)

        missing_list = ", ".join(str(p) for p in missing_local_paths)
        raise FontReadError(
            f"Referenced local font file not found for @font-face #{rule_index} ({family}): {missing_list}"
        )

    def _inspect_data_uri(self, raw_url: str, *, family: str, rule_index: int) -> FontMetadata:
        """Decode and inspect an inline base64 `data:` font URI.

        Args:
            raw_url: Raw `data:` URI string extracted from `url(...)`.
            family: Declared `font-family` name for error context.
            rule_index: One-based `@font-face` rule index.

        Returns:
            `FontMetadata` extracted from the decoded font payload.

        Raises:
            FontReadError: If the URI is not valid base64, exceeds 20 MB, or is not a valid font.
        """
        match = _DATA_URI_RE.match(raw_url.strip())
        if not match:
            raise FontReadError(
                f"Unsupported or non-base64 data URI in @font-face #{rule_index} ({family})"
            )
        payload = "".join(match.group(1).split())
        try:
            decoded = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise FontReadError(
                f"Malformed base64 data URI in @font-face #{rule_index} ({family}): {exc}"
            ) from exc
        if len(decoded) > _MAX_DATA_URI_BYTES:
            raise FontReadError(
                f"Decoded data URI font exceeds 20 MB limit in @font-face #{rule_index} ({family})"
            )
        return self._font_inspector.inspect_bytes(decoded, source_label=f"data-uri:#{rule_index}({family})")

    @staticmethod
    def _resolve_local_path(raw_url: str, *, base_dir: Path, asset_root: Path | None) -> Path:
        """Resolve a local CSS `url(...)` target safely against `base_dir` or `asset_root`.

        Args:
            raw_url: Raw relative, root-relative, or `file://` URL string.
            base_dir: Directory of the stylesheet containing the declaration.
            asset_root: Optional root directory for leading-slash paths.

        Returns:
            Resolved filesystem `Path`.
        """
        stripped = raw_url.split("#", maxsplit=1)[0].split("?", maxsplit=1)[0]
        decoded = unquote(stripped.strip())
        if decoded.startswith("file://"):
            decoded = decoded[len("file://") :]
            return Path(decoded).resolve()
        if decoded.startswith("/"):
            root = asset_root if asset_root is not None else base_dir
            return (root / decoded.lstrip("/")).resolve()
        return (base_dir / decoded).resolve()

    @staticmethod
    def _normalize_style(raw_style: str) -> str:
        """Normalize CSS `font-style` token.

        Args:
            raw_style: Raw CSS `font-style` property value.

        Returns:
            Case-folded normalized style string (default `"normal"`).
        """
        cleaned = " ".join(raw_style.casefold().split())
        return cleaned or "normal"

    @staticmethod
    def _normalize_weight(raw_weight: str) -> str:
        """Normalize CSS `font-weight` keywords (`normal`/`bold`) and numeric ranges.

        Args:
            raw_weight: Raw CSS `font-weight` property value.

        Returns:
            Canonical weight string (`"400"`, `"700"`, numeric value, or variable range).
        """
        cleaned = " ".join(raw_weight.casefold().split())
        if not cleaned or cleaned == "normal":
            return "400"
        if cleaned == "bold":
            return "700"
        return cleaned

    @staticmethod
    def _parse_selector_font_families(
        style_blocks: list[tuple[str, str]],
    ) -> list[CssFontFamilyDeclaration]:
        """Extract `font-family` stack declarations from non-`@font-face` CSS selector rules.

        Args:
            style_blocks: Sequence of `(selector, declaration_body)` tuples.

        Returns:
            List of parsed `CssFontFamilyDeclaration` instances.
        """
        declarations: list[CssFontFamilyDeclaration] = []
        for selector, body in style_blocks:
            for decl in _split_top_level(body, ";"):
                item = decl.strip()
                if not item or ":" not in item:
                    continue
                prop, val = item.split(":", maxsplit=1)
                if prop.strip().casefold() != "font-family":
                    continue
                raw_val = val.strip()
                families = tuple(
                    cleaned
                    for token in _split_top_level(raw_val, ",")
                    if (cleaned := _strip_quotes(token))
                )
                if families:
                    declarations.append(
                        CssFontFamilyDeclaration(
                            selector=selector,
                            raw_value=raw_val,
                            families=families,
                        )
                    )
        return declarations
