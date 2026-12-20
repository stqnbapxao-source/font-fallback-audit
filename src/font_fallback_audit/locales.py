"""Built-in i18n locale character sets for Latin-script webfont fallback auditing."""

from __future__ import annotations

import unicodedata
from typing import Sequence

from .models import LocaleSpec, UnknownLocaleError

_ASCII_ALNUM: tuple[str, ...] = tuple(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
)


def _vietnamese_diacritics() -> tuple[str, ...]:
    """Build the complete ordered set of 135 precomposed Vietnamese diacritics and Dong sign.

    Returns:
        Tuple containing lowercase and uppercase accented Vietnamese vowels, `Đ/đ`, and `₫`.
    """
    bases = ("a", "ă", "â", "e", "ê", "i", "o", "ô", "ơ", "u", "ư", "y")
    tones = ("", "\u0300", "\u0301", "\u0309", "\u0303", "\u0323")
    seen: set[str] = set()
    ordered: list[str] = []

    def add_char(ch: str) -> None:
        """Append non-ASCII single-codepoint character if not already recorded.

        Args:
            ch: Single Unicode character candidate.
        """
        if ord(ch) > 127 and ch not in seen:
            seen.add(ch)
            ordered.append(ch)

    for ch in ("ă", "ơ", "ư", "₫", "Đ", "đ"):
        add_char(ch)

    for base in bases:
        for variant in (base, base.upper()):
            for tone in tones:
                composed = unicodedata.normalize("NFC", variant + tone)
                add_char(composed)

    return tuple(ordered)


def _unique_chars(raw: str) -> tuple[str, ...]:
    """Deduplicate whitespace-free characters from a compact string literal.

    Args:
        raw: Whitespace-separated or contiguous character string.

    Returns:
        Tuple of unique non-whitespace characters in appearance order.
    """
    seen: set[str] = set()
    result: list[str] = []
    for ch in raw:
        if ch.isspace() or ch in seen:
            continue
        seen.add(ch)
        result.append(ch)
    return tuple(result)


_BUILTIN_LOCALES: tuple[LocaleSpec, ...] = (
    LocaleSpec(
        code="vi",
        name="Vietnamese",
        diacritics=_vietnamese_diacritics(),
        ascii_required=_ASCII_ALNUM,
        notes="Includes all 132 precomposed tone-marked vowels (ă, â, ê, ô, ơ, ư), Đ/đ, and ₫ (U+20AB).",
    ),
    LocaleSpec(
        code="pl",
        name="Polish",
        diacritics=_unique_chars("ą ć ę ł ń ó ś ź ż Ą Ć Ę Ł Ń Ó Ś Ź Ż"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes Polish kreska/ogonek letters (ł, ś, ź, ż, ą, ć, ę, ń, ó).",
    ),
    LocaleSpec(
        code="tr",
        name="Turkish",
        diacritics=_unique_chars("ç ğ ı ö ş ü Ç Ğ İ Ö Ş Ü"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes dotless ı (U+0131), dotted İ (U+0130), ğ/Ğ, and ş/Ş.",
    ),
    LocaleSpec(
        code="de",
        name="German",
        diacritics=_unique_chars("ä ö ü ß Ä Ö Ü"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes ä, ö, ü, ß (U+00DF) and uppercase umlauts; capital ẞ (U+1E9E) is advisory.",
    ),
    LocaleSpec(
        code="fr",
        name="French",
        diacritics=_unique_chars("à â æ ç é è ê ë î ï ô œ ù û ü ÿ À Â Æ Ç É È Ê Ë Î Ï Ô Œ Ù Û Ü Ÿ"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes œ/Œ (U+0152-0153) and Ÿ (U+0178) often dropped by Latin-1 (U+0000-00FF) subsets.",
    ),
    LocaleSpec(
        code="es",
        name="Spanish",
        diacritics=_unique_chars("á é í ó ú ü ñ Á É Í Ó Ú Ü Ñ ¿ ¡"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes accented vowels, ñ/Ñ, and inverted punctuation ¿/¡.",
    ),
    LocaleSpec(
        code="cs",
        name="Czech",
        diacritics=_unique_chars("á č ď é ě í ň ó ř š ť ú ů ý ž Á Č Ď É Ě Í Ň Ó Ř Š Ť Ú Ů Ý Ž"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes Czech caron/ring letters (č, ď, ě, ň, ř, š, ť, ů, ž).",
    ),
    LocaleSpec(
        code="ro",
        name="Romanian",
        diacritics=_unique_chars("ă â î ș ț Ă Â Î Ș Ț"),
        ascii_required=_ASCII_ALNUM,
        notes="Requires comma-below ș/ț (U+0218-021B), distinct from Turkish cedilla ş/ţ (U+015E-0163).",
    ),
    LocaleSpec(
        code="pt",
        name="Portuguese",
        diacritics=_unique_chars("á â ã à ç é ê í ó ô õ ú ü Á Â Ã À Ç É Ê Í Ó Ô Õ Ú Ü"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes Portuguese tilde/circumflex/cedilla vowels (ã, õ, â, ê, ô, ç).",
    ),
    LocaleSpec(
        code="hu",
        name="Hungarian",
        diacritics=_unique_chars("á é í ó ö ő ú ü ű Á É Í Ó Ö Ő Ú Ü Ű"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes double-acute ő/Ő (U+0150-0151) and ű/Ű (U+0170-0171) outside Latin-1.",
    ),
    LocaleSpec(
        code="sk",
        name="Slovak",
        diacritics=_unique_chars("á ä č ď é í ĺ ľ ň ó ô ŕ š ť ú ý ž Á Ä Č Ď É Í Ĺ Ľ Ň Ó Ô Ŕ Š Ť Ú Ý Ž"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes Slovak acute/caron/circumflex letters (ĺ, ľ, ŕ, ô, ä, č, ž).",
    ),
    LocaleSpec(
        code="it",
        name="Italian",
        diacritics=_unique_chars("à è é ì ò ó ù À È É Ì Ò Ó Ù"),
        ascii_required=_ASCII_ALNUM,
        notes="Includes grave and acute accented Italian vowels.",
    ),
)


class LocaleRegistry:
    """Lookup registry for built-in BCP-47 webfont locale specifications."""

    def __init__(self, locales: Sequence[LocaleSpec] = _BUILTIN_LOCALES) -> None:
        """Initialize the registry indexed by lowercase primary language subtag.

        Args:
            locales: Sequence of `LocaleSpec` entries to register.
        """
        self._by_code: dict[str, LocaleSpec] = {spec.code.casefold(): spec for spec in locales}

    def supported_codes(self) -> tuple[str, ...]:
        """Return all registered primary locale codes in declaration order.

        Returns:
            Tuple of supported locale codes such as `("vi", "pl", "tr", ...)`.
        """
        return tuple(self._by_code.keys())

    def list_all(self) -> tuple[LocaleSpec, ...]:
        """Return every registered `LocaleSpec`.

        Returns:
            Tuple of all built-in `LocaleSpec` definitions.
        """
        return tuple(self._by_code.values())

    def resolve(self, locale_tag: str) -> LocaleSpec:
        """Resolve a language tag (e.g. `vi` or `vi-VN`) to a `LocaleSpec`.

        Args:
            locale_tag: Locale code or BCP-47 tag such as `pl-PL` or `tr_TR`.

        Returns:
            Matching `LocaleSpec` instance.

        Raises:
            UnknownLocaleError: If the tag is empty or does not match a built-in locale.
        """
        cleaned = locale_tag.strip()
        if not cleaned:
            raise UnknownLocaleError(locale_tag, self.supported_codes())
        primary = cleaned.replace("_", "-").casefold().split("-", maxsplit=1)[0]
        spec = self._by_code.get(primary)
        if spec is None:
            raise UnknownLocaleError(locale_tag, self.supported_codes())
        return spec

    def resolve_many(self, raw: str | Sequence[str]) -> tuple[LocaleSpec, ...]:
        """Parse and deduplicate one or more locale tags from a CLI string or sequence.

        Args:
            raw: Comma/space-separated locale string or sequence of locale tags.

        Returns:
            Deduplicated tuple of resolved `LocaleSpec` instances in input order.

        Raises:
            UnknownLocaleError: If any token is blank or unsupported.
        """
        if isinstance(raw, str):
            tokens = [part.strip() for chunk in raw.split(",") for part in chunk.split()]
            if not tokens:
                raise UnknownLocaleError(raw, self.supported_codes())
        else:
            tokens = [str(item).strip() for item in raw]
            if not tokens:
                raise UnknownLocaleError("", self.supported_codes())

        seen: set[str] = set()
        resolved: list[LocaleSpec] = []
        for token in tokens:
            spec = self.resolve(token)
            if spec.code not in seen:
                seen.add(spec.code)
                resolved.append(spec)
        return tuple(resolved)
