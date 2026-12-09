#!/usr/bin/env python3
"""Verify bidirectional SVG <-> source-cell traceability and numeric consistency."""

from __future__ import annotations

import argparse
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from inspect_data import load_table


def _parse_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        return float(val)
    try:
        num = float(str(val).strip().replace(",", ""))
        return None if (math.isnan(num) or math.isinf(num)) else num
    except ValueError:
        return None


def _collect_svg_ids(svg_path: Path) -> set[str]:
    tree = ET.parse(svg_path)
    return {el.attrib["id"] for el in tree.getroot().iter() if "id" in el.attrib}


def _resolve_source_path(
    file_ref: str,
    base_dir: Path,
    source_files_meta: dict[str, Any] | None = None,
) -> Path:
    p = Path(file_ref)
    if p.is_absolute() or p.exists():
        return p
    cand = base_dir / p
    if cand.exists():
        return cand
    if source_files_meta and file_ref in source_files_meta:
        rp = source_files_meta[file_ref].get("resolved_path")
        if rp and Path(rp).exists():
            return Path(rp)
    return p


def verify_traceability(
    svg_path: str | Path,
    trace_map_path: str | Path,
    tolerance: float = 1e-6,
) -> dict[str, Any]:
    """
    Verify:
    1) Every series and value element_id in trace_map exists in the SVG XML.
    2) Every plotted value matches the physical source cell (row, column) in the source file.
    3) Structural sampling (first/mid/last) per series/panel is present.
    """
    svg_p = Path(svg_path)
    tm_p = Path(trace_map_path)
    trace_map = json.loads(tm_p.read_text(encoding="utf-8"))

    svg_ids = _collect_svg_ids(svg_p)
    content_map = trace_map.get("content_map", {})
    series_items = content_map.get("series", [])
    value_items = content_map.get("values", [])

    missing_series_ids: list[str] = []
    for s in series_items:
        eid = s.get("element_id", "")
        if eid and eid not in svg_ids:
            missing_series_ids.append(eid)

    # Cache loaded tables keyed by (file, sheet)
    table_cache: dict[tuple[str, str | None], dict[int, dict[str, Any]]] = {}
    file_hashes_actual: dict[str, str] = {}

    missing_value_ids: list[str] = []
    value_mismatches: list[dict[str, Any]] = []
    missing_source_cells: list[dict[str, Any]] = []
    verified_count = 0

    for item in value_items:
        eid = item.get("element_id", "")
        if not eid or eid not in svg_ids:
            missing_value_ids.append(eid or "<empty>")

        sc = item.get("source_cell", {})
        src_file = sc.get("file", "")
        src_sheet = sc.get("sheet")
        src_row = sc.get("row")
        src_col = sc.get("column")

        key = (src_file, src_sheet)
        if key not in table_cache:
            resolved = _resolve_source_path(src_file, tm_p.parent, trace_map.get("source_files"))
            if not resolved.exists():
                missing_source_cells.append({"element_id": eid, "error": f"Source file not found: {src_file}"})
                continue
            loaded = load_table(resolved, sheet=src_sheet)
            file_hashes_actual[src_file] = loaded["meta"]["sha256"]
            row_idx = {rec["__source_row__"]: rec for rec in loaded["records"]}
            table_cache[key] = row_idx

        row_map = table_cache[key]
        rec = row_map.get(src_row)
        if rec is None or src_col not in rec:
            missing_source_cells.append({"element_id": eid, "source_cell": sc, "error": "Row or column not found"})
            continue

        actual_raw = rec[src_col]
        expected_val = item.get("value")
        exp_num = _parse_float(expected_val)
        act_num = _parse_float(actual_raw)

        if exp_num is not None and act_num is not None:
            if abs(exp_num - act_num) <= tolerance * max(1.0, abs(act_num)):
                verified_count += 1
            else:
                value_mismatches.append(
                    {
                        "element_id": eid,
                        "source_cell": sc,
                        "plotted_value": exp_num,
                        "source_value": act_num,
                    }
                )
        elif str(expected_val).strip() == str(actual_raw).strip():
            verified_count += 1
        else:
            value_mismatches.append(
                {
                    "element_id": eid,
                    "source_cell": sc,
                    "plotted_value": expected_val,
                    "source_value": actual_raw,
                }
            )

    # Structural sampling (first / middle / last) per (panel, series)
    by_group: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in value_items:
        by_group.setdefault((str(item.get("panel", "")), str(item.get("series", ""))), []).append(item)

    structural_samples: dict[str, list[str]] = {}
    for (panel, series), items in by_group.items():
        if len(items) == 1:
            picks = [items[0]]
        elif len(items) == 2:
            picks = [items[0], items[-1]]
        else:
            picks = [items[0], items[len(items) // 2], items[-1]]
        structural_samples[f"{panel}:{series}"] = [p.get("element_id", "") for p in picks]

    # Verify source file SHA-256 against recorded hashes if provided
    hash_mismatches: list[dict[str, str]] = []
    recorded_sources = trace_map.get("source_files", {})
    for sf, info in recorded_sources.items():
        rec_hash = info.get("sha256")
        act_hash = file_hashes_actual.get(sf)
        if rec_hash and act_hash and rec_hash != act_hash:
            hash_mismatches.append({"file": sf, "recorded": rec_hash, "actual": act_hash})

    passed = (
        len(value_items) > 0
        and len(missing_series_ids) == 0
        and len(missing_value_ids) == 0
        and len(value_mismatches) == 0
        and len(missing_source_cells) == 0
        and len(hash_mismatches) == 0
    )

    return {
        "passed": passed,
        "svg_id_count": len(svg_ids),
        "series_count": len(series_items),
        "value_count": len(value_items),
        "verified_value_count": verified_count,
        "missing_series_ids": missing_series_ids,
        "missing_value_ids": missing_value_ids,
        "value_mismatches": value_mismatches,
        "missing_source_cells": missing_source_cells,
        "hash_mismatches": hash_mismatches,
        "structural_samples": structural_samples,
    }


def query_trace_map(trace_map_path: str | Path, element_id: str | None = None, source_row: int | None = None) -> dict[str, Any]:
    """Bidirectional lookup: element_id -> source_cell OR source_row -> element_ids."""
    tm = json.loads(Path(trace_map_path).read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    if element_id is not None:
        out["query_element_id"] = element_id
        out["source"] = tm.get("element_to_source", {}).get(element_id)
    if source_row is not None:
        out["query_source_row"] = source_row
        matches = []
        for k, v in tm.get("source_to_elements", {}).items():
            if f":row:{source_row}:" in k or k.endswith(f":row:{source_row}"):
                matches.append({"source_key": k, "elements": v})
        out["elements"] = matches
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify SVG <-> source-table traceability and run bidirectional queries.")
    parser.add_argument("--svg", required=False, help="Path to exported SVG")
    parser.add_argument("--trace-map", required=True, help="Path to *_trace_map.json")
    parser.add_argument("--query-id", default=None, help="Lookup source cell for an SVG element id")
    parser.add_argument("--query-row", type=int, default=None, help="Lookup SVG element IDs for a physical source row")
    parser.add_argument("--out", default=None, help="Optional output JSON path")
    args = parser.parse_args()

    result: dict[str, Any] = {}
    if args.svg:
        result["verification"] = verify_traceability(args.svg, args.trace_map)
    if args.query_id is not None or args.query_row is not None:
        result["query"] = query_trace_map(args.trace_map, element_id=args.query_id, source_row=args.query_row)

    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)

    if "verification" in result and not result["verification"]["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
