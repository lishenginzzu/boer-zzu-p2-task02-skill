#!/usr/bin/env python3
"""Six-category automated scientific chart audit (entities, spatial layout, data encoding, legends, editable SVG, export compliance)."""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

os.environ.setdefault("MPLBACKEND", "Agg")

from trace_svg import verify_traceability


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _extract_svg_info(svg_path: Path) -> dict[str, Any]:
    tree = ET.parse(svg_path)
    root = tree.getroot()
    texts: list[str] = []
    text_node_count = 0
    group_ids: list[str] = []
    all_ids: list[str] = []

    for el in root.iter():
        tag = _local_name(el.tag)
        if "id" in el.attrib:
            all_ids.append(el.attrib["id"])
            if tag == "g":
                group_ids.append(el.attrib["id"])
        if tag == "text":
            text_node_count += 1
            joined = "".join(el.itertext()).strip()
            if joined:
                texts.append(joined)

    full_text = "\n".join(texts)
    tofu_chars = [ch for ch in full_text if ch in ("\ufffd", "\u25a1")]
    return {
        "width": root.attrib.get("width", ""),
        "height": root.attrib.get("height", ""),
        "viewBox": root.attrib.get("viewBox", ""),
        "text_node_count": text_node_count,
        "texts": texts,
        "full_text": full_text,
        "group_ids": group_ids,
        "all_ids": all_ids,
        "tofu_chars": tofu_chars,
    }


def _whole_word_unit_present(unit: str, text_corpus: str) -> bool:
    if not unit:
        return True
    pattern = r"(?<![A-Za-z0-9_])" + re.escape(unit) + r"(?![A-Za-z0-9_])"
    return re.search(pattern, text_corpus) is not None


def _inspect_png(png_path: Path) -> dict[str, Any]:
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return {"valid": False, "error": "Invalid PNG signature"}

    width = height = 0
    dpi_x = dpi_y = None
    pos = 8
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk_data = data[pos + 8 : pos + 8 + length]
        if ctype == b"IHDR" and len(chunk_data) >= 8:
            width, height = struct.unpack(">II", chunk_data[:8])
        elif ctype == b"pHYs" and len(chunk_data) == 9:
            ppu_x, ppu_y, unit_spec = struct.unpack(">IIB", chunk_data)
            if unit_spec == 1:  # meters -> inches
                dpi_x = round(ppu_x / 39.3700787, 1)
                dpi_y = round(ppu_y / 39.3700787, 1)
        pos += 12 + length
        if ctype == b"IEND":
            break

    non_bg_ratio = None
    try:
        import matplotlib.image as mpimg
        import numpy as np

        arr = mpimg.imread(png_path)
        if arr.ndim == 3 and arr.shape[2] >= 3:
            rgb = arr[:, :, :3]
            if arr.shape[2] == 4:
                alpha = arr[:, :, 3]
                non_bg = np.logical_and(alpha > 0.05, np.any(rgb < 0.98, axis=2))
            else:
                non_bg = np.any(rgb < 0.98, axis=2)
            non_bg_ratio = round(float(np.mean(non_bg)), 4)
    except Exception:  # noqa: BLE001
        pass

    return {
        "valid": width > 0 and height > 0,
        "bytes": len(data),
        "width_px": width,
        "height_px": height,
        "dpi_x": dpi_x,
        "dpi_y": dpi_y,
        "non_bg_ink_ratio": non_bg_ratio,
    }


def _inspect_pdf(pdf_path: Path, expect_texts: list[str]) -> dict[str, Any]:
    raw = pdf_path.read_bytes()
    if not raw.startswith(b"%PDF-"):
        return {"valid": False, "error": "Invalid PDF header"}
    info: dict[str, Any] = {"valid": True, "bytes": len(raw), "pages": None, "extracted_chars": None, "missing_expected_text": []}
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        info["pages"] = len(reader.pages)
        extracted = "\n".join((p.extract_text() or "") for p in reader.pages)
        info["extracted_chars"] = len(extracted.strip())
        missing = [t for t in expect_texts if t not in extracted]
        info["missing_expected_text"] = missing
    except ImportError:
        # Pure stdlib fallback: check Font objects exist in PDF bytes
        info["font_objects_detected"] = b"/Font" in raw
        info["note"] = "pypdf not installed; text-layer substring check skipped."
    return info


def run_audit(
    svg_path: str | Path,
    trace_map_path: str | Path,
    png_path: str | Path | None = None,
    pdf_path: str | Path | None = None,
    spec_path: str | Path | None = None,
    font_report_path: str | Path | None = None,
    layout_report_path: str | Path | None = None,
    expect_texts: list[str] | None = None,
) -> dict[str, Any]:
    """Run all 6 chart quality audit categories and emit structured pass/warn/fail results."""
    svg_p = Path(svg_path)
    tm_p = Path(trace_map_path)
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8")) if spec_path and Path(spec_path).exists() else {}
    trace_map = json.loads(tm_p.read_text(encoding="utf-8"))
    font_rep = json.loads(Path(font_report_path).read_text(encoding="utf-8")) if font_report_path and Path(font_report_path).exists() else None
    layout_rep = json.loads(Path(layout_report_path).read_text(encoding="utf-8")) if layout_report_path and Path(layout_report_path).exists() else None

    svg_info = _extract_svg_info(svg_p)
    corpus = svg_info["full_text"]
    panels_spec = spec.get("panels", [])
    panels_meta = trace_map.get("panels", [])

    # 1. Scientific entities & units
    entity_issues: list[str] = []
    expected_entities = list(expect_texts or [])
    for p in panels_spec:
        for key in ("x_label", "y_label", "title"):
            if p.get(key):
                expected_entities.append(str(p[key]))
        if p.get("unit") and not _whole_word_unit_present(str(p["unit"]), corpus):
            entity_issues.append(f"Panel '{p.get('id')}': declared unit '{p['unit']}' not found as whole word in SVG text.")
    missing_entities = [e for e in expected_entities if e and e not in corpus]
    if missing_entities:
        entity_issues.append(f"Missing expected text/entities in SVG: {missing_entities}")
    cat_entities = {
        "status": "pass" if not entity_issues else "fail",
        "checked_entities": len(expected_entities),
        "issues": entity_issues,
    }

    # 2. Spatial layout
    layout_issues: list[str] = []
    if not svg_info["width"] or not svg_info["height"]:
        layout_issues.append("SVG missing width or height attribute.")
    if layout_rep and not layout_rep.get("passed", True):
        layout_issues.append(f"Detected {layout_rep.get('overlap_count')} text/legend overlap(s): {layout_rep.get('overlaps')}")
    cat_spatial = {
        "status": "pass" if not layout_issues else "fail",
        "svg_dimensions": {"width": svg_info["width"], "height": svg_info["height"]},
        "overlaps": layout_rep.get("overlaps", []) if layout_rep else [],
        "issues": layout_issues,
    }

    # 3. Data encoding & traceability
    trace_ver = verify_traceability(svg_p, tm_p)
    encoding_issues: list[str] = []
    if not trace_ver["passed"]:
        encoding_issues.append("Traceability or numeric match verification failed (see trace_verification).")
    for p in panels_spec:
        if p.get("error_col") and not p.get("error_type"):
            encoding_issues.append(f"Panel '{p.get('id')}': error_col '{p['error_col']}' lacks error_type (SD/SEM/CI).")
    for pm in panels_meta:
        ylim = pm.get("y_lim")
        pmin, pmax = pm.get("plotted_min"), pm.get("plotted_max")
        if ylim and pmin is not None and pmax is not None:
            if ylim[0] > pmin + 1e-6 or ylim[1] < pmax - 1e-6:
                encoding_issues.append(f"Panel '{pm.get('panel')}': y_lim {ylim} truncates plotted range [{pmin}, {pmax}].")
    cat_encoding = {
        "status": "pass" if not encoding_issues else "fail",
        "trace_verification": trace_ver,
        "issues": encoding_issues,
    }

    # 4. Legends & annotations
    legend_issues: list[str] = []
    for p in panels_spec:
        pid = p.get("id")
        if p.get("type", "bar") != "pie":
            if not p.get("y_label"):
                legend_issues.append(f"Panel '{pid}': missing y_label.")
            if not p.get("x_label"):
                legend_issues.append(f"Panel '{pid}': missing x_label.")
        anns = p.get("annotations", {})
        for sig in (anns.get("significance", []) if isinstance(anns, dict) else []):
            lbl = str(sig.get("label", ""))
            if lbl and lbl not in corpus:
                legend_issues.append(f"Panel '{pid}': significance annotation '{lbl}' not found in SVG.")
    for pm in panels_meta:
        mode = pm.get("legend_mode")
        exp_labels = pm.get("expected_legend_labels", [])
        if mode in ("series", "categories"):
            missing_leg = [lb for lb in exp_labels if lb not in corpus]
            if missing_leg:
                legend_issues.append(f"Panel '{pm.get('panel')}' ({mode} legend): missing labels {missing_leg}.")
    cat_legends = {
        "status": "pass" if not legend_issues else "fail",
        "issues": legend_issues,
    }

    # 5. Editable source
    editable_issues: list[str] = []
    if svg_info["text_node_count"] == 0:
        editable_issues.append("SVG contains 0 <text> nodes (text may have been converted to paths).")
    if svg_info["tofu_chars"]:
        editable_issues.append(f"SVG contains tofu/replacement characters: {svg_info['tofu_chars']}")
    if not svg_info["group_ids"]:
        editable_issues.append("SVG contains no <g id='...'> semantic layer groups.")
    if font_rep and not font_rep.get("coverage", {}).get("passed", True):
        editable_issues.append(f"Missing font glyphs detected: {font_rep['coverage'].get('missing_glyphs')}")
    cat_editable = {
        "status": "pass" if not editable_issues else "fail",
        "text_node_count": svg_info["text_node_count"],
        "group_id_count": len(svg_info["group_ids"]),
        "font_coverage_passed": font_rep.get("coverage", {}).get("passed") if font_rep else None,
        "issues": editable_issues,
    }

    # 6. Export compliance
    export_issues: list[str] = []
    png_info = None
    if png_path:
        png_p = Path(png_path)
        if not png_p.exists() or png_p.stat().st_size == 0:
            export_issues.append(f"PNG missing or empty: {png_p}")
        else:
            png_info = _inspect_png(png_p)
            if not png_info.get("valid"):
                export_issues.append(f"Invalid PNG: {png_info.get('error')}")
            if png_info.get("dpi_x") is not None and png_info["dpi_x"] < 299:
                export_issues.append(f"PNG DPI {png_info['dpi_x']} is below 300.")
            if png_info.get("non_bg_ink_ratio") is not None and png_info["non_bg_ink_ratio"] < 0.005:
                export_issues.append(f"PNG appears nearly blank (ink ratio {png_info['non_bg_ink_ratio']}).")

    pdf_info = None
    if pdf_path:
        pdf_p = Path(pdf_path)
        if not pdf_p.exists() or pdf_p.stat().st_size == 0:
            export_issues.append(f"PDF missing or empty: {pdf_p}")
        else:
            check_strings = [p["y_label"] for p in panels_spec if p.get("y_label")] + list(expect_texts or [])
            pdf_info = _inspect_pdf(pdf_p, check_strings)
            if not pdf_info.get("valid"):
                export_issues.append(f"Invalid PDF: {pdf_info.get('error')}")
            if pdf_info.get("missing_expected_text"):
                export_issues.append(f"PDF text layer missing expected strings: {pdf_info['missing_expected_text']}")
            if pdf_info.get("extracted_chars") == 0:
                export_issues.append("PDF extracted text layer has 0 characters.")

    cat_export = {
        "status": "pass" if not export_issues else "fail",
        "svg_bytes": svg_p.stat().st_size if svg_p.exists() else 0,
        "png": png_info,
        "pdf": pdf_info,
        "issues": export_issues,
    }

    categories = {
        "scientific_entities": cat_entities,
        "spatial_layout": cat_spatial,
        "data_encoding": cat_encoding,
        "legends_and_annotations": cat_legends,
        "editable_source": cat_editable,
        "export_compliance": cat_export,
    }
    passed = all(c["status"] == "pass" for c in categories.values())

    return {
        "passed": passed,
        "categories": categories,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 6-category automated audit on scientific chart outputs.")
    parser.add_argument("--svg", required=True, help="Path to exported SVG")
    parser.add_argument("--trace-map", required=True, help="Path to *_trace_map.json")
    parser.add_argument("--png", default=None, help="Path to exported PNG")
    parser.add_argument("--pdf", default=None, help="Path to exported PDF")
    parser.add_argument("--spec", default=None, help="Path to chart_spec.json")
    parser.add_argument("--font-report", default=None, help="Path to *_font_report.json")
    parser.add_argument("--layout-report", default=None, help="Path to *_layout_report.json")
    parser.add_argument("--expect-text", action="append", default=[], help="Expected text substring (repeatable)")
    parser.add_argument("--out", default=None, help="Output JSON report path")
    args = parser.parse_args()

    report = run_audit(
        svg_path=args.svg,
        trace_map_path=args.trace_map,
        png_path=args.png,
        pdf_path=args.pdf,
        spec_path=args.spec,
        font_report_path=args.font_report,
        layout_report_path=args.layout_report,
        expect_texts=args.expect_text,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
