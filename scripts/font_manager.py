#!/usr/bin/env python3
"""Font probing, CJK/Latin fallback stack selection, editable rcParams, and glyph coverage check."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Iterable

os.environ.setdefault("MPLBACKEND", "Agg")

import matplotlib as mpl
from matplotlib import font_manager
from matplotlib.ft2font import FT2Font


LATIN_PRIORITY = [
    "Arial",
    "Helvetica",
    "Liberation Sans",
    "Nimbus Sans",
    "DejaVu Sans",
]

CJK_PRIORITY = [
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "Source Han Sans SC",
    "WenQuanYi Micro Hei",
    "WenQuanYi Zen Hei",
    "Microsoft YaHei",
    "SimHei",
    "PingFang SC",
    "Arial Unicode MS",
]

SUPERSCRIPT_CHARS = set("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ₀₁₂₃₄₅₆₇₈₉₊₋")


def _build_font_index() -> tuple[dict[str, list[str]], dict[str, set[int | str]]]:
    index: dict[str, list[str]] = {}
    weights: dict[str, set[int | str]] = {}
    for entry in font_manager.fontManager.ttflist:
        low = entry.name.lower()
        index.setdefault(low, []).append(entry.fname)
        weights.setdefault(low, set()).add(entry.weight)
    return index, weights


def _has_regular_weight(font_weights: set[int | str]) -> bool:
    return any(w in ("normal", "regular", 400, 500) for w in font_weights)


def select_font_stack(prefer_cjk: bool = False) -> tuple[list[str], dict[str, str]]:
    """Select an ordered sans-serif font stack available in the current container."""
    idx, weights = _build_font_index()
    available_names = {entry.name.lower(): entry.name for entry in font_manager.fontManager.ttflist}

    latin_found = [available_names[c.lower()] for c in LATIN_PRIORITY if c.lower() in idx]
    cjk_regular = [
        available_names[c.lower()]
        for c in CJK_PRIORITY
        if c.lower() in idx and _has_regular_weight(weights.get(c.lower(), set()))
    ]
    cjk_any = [
        available_names[c.lower()]
        for c in CJK_PRIORITY
        if c.lower() in idx and available_names[c.lower()] not in cjk_regular
    ]
    cjk_found = cjk_regular + cjk_any

    if not cjk_found:
        for low_name, orig_name in sorted(available_names.items()):
            if any(k in low_name for k in ("cjk", "han", "yahei", "simhei", "micro hei", "zen hei", "pingfang", "noto sans sc")):
                cjk_found.append(orig_name)

    stack: list[str] = []
    if prefer_cjk:
        ordered = cjk_found + latin_found
    else:
        ordered = latin_found + cjk_found

    for name in ordered:
        if name not in stack:
            stack.append(name)
    if "DejaVu Sans" not in stack:
        stack.append("DejaVu Sans")

    resolved_files: dict[str, str] = {}
    for name in stack:
        files = idx.get(name.lower(), [])
        if files:
            resolved_files[name] = files[0]

    return stack, resolved_files


def configure_editable_rcparams(prefer_cjk: bool = False) -> dict[str, Any]:
    """Apply publication-grade, editable SVG/PDF rcParams and return the selected font stack."""
    stack, resolved_files = select_font_stack(prefer_cjk=prefer_cjk)
    mpl.rcParams["svg.fonttype"] = "none"
    mpl.rcParams["pdf.fonttype"] = 42
    mpl.rcParams["ps.fonttype"] = 42
    mpl.rcParams["axes.unicode_minus"] = False
    mpl.rcParams["font.family"] = "sans-serif"
    mpl.rcParams["font.sans-serif"] = stack
    return {
        "svg_fonttype": "none",
        "pdf_fonttype": 42,
        "selected_stack": stack,
        "resolved_files": resolved_files,
    }


def _strip_mathtext(text: str) -> str:
    """Remove $...$ mathtext delimiters when checking literal character cmap coverage."""
    if "$" not in text:
        return text
    # Keep inner letters/digits as approximate check while avoiding raw LaTeX syntax noise
    out = []
    in_math = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "$" and (i == 0 or text[i - 1] != "\\"):
            in_math = not in_math
            i += 1
            continue
        if in_math and ch in "{}\\^_":
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def check_glyph_coverage(texts: Iterable[str], prefer_cjk: bool = False) -> dict[str, Any]:
    """Check whether every unique non-whitespace character in texts is covered by the resolved font stack."""
    stack, resolved_files = select_font_stack(prefer_cjk=prefer_cjk)
    charmaps: list[tuple[str, set[int]]] = []
    for name in stack:
        fpath = resolved_files.get(name)
        if not fpath or not Path(fpath).exists():
            continue
        try:
            ft = FT2Font(fpath)
            cmap = set(ft.get_charmap().keys())
            charmaps.append((name, cmap))
        except Exception:  # noqa: BLE001
            continue

    unique_chars: set[str] = set()
    for t in texts:
        cleaned = _strip_mathtext(str(t))
        for ch in cleaned:
            if not ch.isspace():
                unique_chars.add(ch)

    missing: list[dict[str, str]] = []
    hints: list[str] = []
    covered_by_primary: dict[str, str] = {}

    for ch in sorted(unique_chars):
        cp = ord(ch)
        found_font = None
        for fname, cmap in charmaps:
            if cp in cmap:
                found_font = fname
                break
        if found_font is None:
            missing.append({"char": ch, "codepoint": f"U+{cp:04X}"})
            if ch in SUPERSCRIPT_CHARS:
                hints.append(f"Character '{ch}' (U+{cp:04X}) missing in fonts; use Matplotlib mathtext (e.g. $10^{{-3}}$).")
        else:
            covered_by_primary[ch] = found_font

    primary_missing_cjk = []
    if charmaps:
        p_name, p_cmap = charmaps[0]
        for ch in sorted(unique_chars):
            if ord(ch) not in p_cmap:
                primary_missing_cjk.append({"char": ch, "codepoint": f"U+{ord(ch):04X}", "fallback": covered_by_primary.get(ch, "NONE")})

    return {
        "selected_stack": stack,
        "resolved_files": resolved_files,
        "checked_unique_chars": len(unique_chars),
        "missing_glyphs": missing,
        "primary_font_fallbacks": primary_missing_cjk[:30],
        "hints": sorted(set(hints)),
        "passed": len(missing) == 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe fonts and verify glyph coverage for scientific charts.")
    parser.add_argument("--check-text", action="append", default=[], help="Text string to check (repeatable)")
    parser.add_argument("--prefer-cjk", action="store_true", help="Prioritize CJK fonts before Latin fonts")
    parser.add_argument("--out", default=None, help="Optional output JSON path")
    args = parser.parse_args()

    cfg = configure_editable_rcparams(prefer_cjk=args.prefer_cjk)
    texts = args.check_text or ["Control vs Treatment (μM, n = 6, ±SD)"]
    cov = check_glyph_coverage(texts, prefer_cjk=args.prefer_cjk)
    report = {**cfg, "coverage": cov}

    out_str = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(out_str + "\n", encoding="utf-8")
    else:
        print(out_str)
    return 0 if cov["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
