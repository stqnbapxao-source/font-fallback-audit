"""Generate clean synthetic MIT TTF and WOFF2 demo fonts via `fontTools.fontBuilder`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Iterable

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

# Allow running directly before package installation.
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from font_fallback_audit.locales import LocaleRegistry  # noqa: E402


def _build_synthetic_font(
    target: Path,
    *,
    family: str,
    style: str,
    weight_class: int,
    codepoints: Iterable[int],
    flavor: str | None = None,
) -> None:
    """Create a minimal spec-compliant synthetic font with rectangular placeholder outlines.

    Args:
        target: Output `.ttf` or `.woff2` path.
        family: Font family name written to the `name` table.
        style: Subfamily name (e.g. `"Regular"` or `"Bold"`).
        weight_class: OS/2 weight class integer (`400`, `700`, etc.).
        codepoints: Iterable of Unicode scalar values to map in `cmap`.
        flavor: Optional container flavor (`"woff2"` or `None` for `.ttf`).
    """
    unique_cps = sorted(set(codepoints))
    glyph_order = [".notdef"] + [f"uni{cp:04X}" for cp in unique_cps]
    cmap = {cp: f"uni{cp:04X}" for cp in unique_cps}

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)

    glyf = {}
    metrics = {}
    for gname in glyph_order:
        pen = TTGlyphPen(None)
        if gname == "uni0020":
            metrics[gname] = (300, 0)
            glyf[gname] = pen.glyph()
            continue
        pen.moveTo((80, 0))
        pen.lineTo((80, 700))
        pen.lineTo((520, 700))
        pen.lineTo((520, 0))
        pen.closePath()
        glyf[gname] = pen.glyph()
        metrics[gname] = (600, 80)

    fb.setupGlyf(glyf)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": style})
    fb.setupOS2(
        sTypoAscender=800,
        sTypoDescender=-200,
        usWinAscent=800,
        usWinDescent=200,
        usWeightClass=weight_class,
    )
    fb.setupPost()
    if flavor:
        fb.font.flavor = flavor

    target.parent.mkdir(parents=True, exist_ok=True)
    fb.font.save(str(target))


def main() -> None:
    """Write synthetic demo font binaries into `examples/`."""
    out_dir = Path(__file__).resolve().parent
    registry = LocaleRegistry()

    latin1_cps = [0x0020, *range(0x0021, 0x007F), *range(0x00A0, 0x0100)]
    vi_diacritics_cps = [ord(ch) for ch in registry.resolve("vi").diacritics]
    all_i18n_cps = set(latin1_cps) | {0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2026}
    for spec in registry.list_all():
        all_i18n_cps.update(ord(ch) for ch in spec.all_characters)

    _build_synthetic_font(
        out_dir / "demo-latin-subset.woff2",
        family="StructMint Sans",
        style="Bold",
        weight_class=700,
        codepoints=latin1_cps,
        flavor="woff2",
    )
    _build_synthetic_font(
        out_dir / "demo-vi-patch.woff2",
        family="StructMint Sans",
        style="Regular",
        weight_class=400,
        codepoints=vi_diacritics_cps,
        flavor="woff2",
    )
    _build_synthetic_font(
        out_dir / "demo-i18n-complete.ttf",
        family="StructMint Sans",
        style="Regular",
        weight_class=400,
        codepoints=all_i18n_cps,
        flavor=None,
    )
    print("Generated demo-latin-subset.woff2, demo-vi-patch.woff2, and demo-i18n-complete.ttf cleanly.")


if __name__ == "__main__":
    main()
