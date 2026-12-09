#!/usr/bin/env python3
"""Inspect CSV/TSV/JSON/XLSX source tables with physical row tracking and anomaly alerts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "--", "missing"}
GREEK_OR_SCI_RE = re.compile(r"[α-ωΑ-Ωμ°±×÷≤≥≈≠¹²³⁴⁵⁶⁷⁸⁹⁰⁻⁺]")


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_number(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        return float(val)
    s = str(val).strip()
    if s.lower() in MISSING_TOKENS:
        return None
    s_clean = s.replace(",", "")
    try:
        num = float(s_clean)
        if math.isnan(num) or math.isinf(num):
            return None
        return num
    except ValueError:
        return None


def _is_missing(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, float) and math.isnan(val):
        return True
    return str(val).strip().lower() in MISSING_TOKENS


def _read_csv_with_fallback(path: Path, delimiter: str) -> tuple[list[str], list[dict[str, Any]], str]:
    encodings = ["utf-8-sig", "utf-8", "gb18030", "gbk", "latin-1"]
    last_err: Exception | None = None
    for enc in encodings:
        try:
            with path.open("r", encoding=enc, newline="") as f:
                reader = csv.reader(f, delimiter=delimiter)
                rows_raw = list(reader)
            if not rows_raw:
                return [], [], enc
            headers = [h.strip() for h in rows_raw[0]]
            records: list[dict[str, Any]] = []
            for phys_row, row in enumerate(rows_raw[1:], start=2):
                if not any(cell.strip() for cell in row):
                    continue
                padded = list(row) + [""] * max(0, len(headers) - len(row))
                rec: dict[str, Any] = {"__source_row__": phys_row, "__cell_ref__": f"row:{phys_row}"}
                for idx, col in enumerate(headers):
                    rec[col] = padded[idx].strip() if idx < len(padded) else ""
                records.append(rec)
            return headers, records, enc
        except UnicodeDecodeError as exc:
            last_err = exc
    raise RuntimeError(f"Unable to decode {path}: {last_err}")


def _col_index_to_letter(idx_1based: int) -> str:
    letters = []
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _read_xlsx_stdlib(path: Path, sheet: str | None) -> tuple[list[str], list[dict[str, Any]], str]:
    """Minimal stdlib XLSX reader when openpyxl is unavailable."""
    with zipfile.ZipFile(path, "r") as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"]
                    shared_strings.append("".join(parts))

        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets = []
        for elem in wb.iter():
            if elem.tag.endswith("}sheet") or elem.tag == "sheet":
                sheets.append((elem.attrib.get("name", "Sheet1"), len(sheets) + 1))
        if not sheets:
            raise ValueError(f"No sheets found in {path}")
        target_name, target_idx = sheets[0]
        if sheet:
            for name, idx in sheets:
                if name == sheet:
                    target_name, target_idx = name, idx
                    break
            else:
                raise ValueError(f"Sheet '{sheet}' not found in {path}; available: {[s[0] for s in sheets]}")

        ws_path = f"xl/worksheets/sheet{target_idx}.xml"
        ws = ET.fromstring(zf.read(ws_path))
        rows_dict: dict[int, dict[int, str]] = {}
        for row_el in ws.iter():
            if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                continue
            r_idx = int(row_el.attrib.get("r", len(rows_dict) + 1))
            row_cells: dict[int, str] = {}
            for c_el in row_el:
                if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                    continue
                ref = c_el.attrib.get("r", "")
                col_letters = "".join(ch for ch in ref if ch.isalpha())
                c_idx = 0
                for ch in col_letters.upper():
                    c_idx = c_idx * 26 + (ord(ch) - 64)
                c_type = c_el.attrib.get("t", "")
                val = ""
                for child in c_el:
                    if child.tag.endswith("}v") or child.tag == "v":
                        val = child.text or ""
                    elif child.tag.endswith("}is") or child.tag == "is":
                        val = "".join(t.text or "" for t in child.iter() if t.tag.endswith("}t") or t.tag == "t")
                if c_type == "s" and val.isdigit():
                    val = shared_strings[int(val)]
                row_cells[c_idx] = val
            if row_cells:
                rows_dict[r_idx] = row_cells

    if not rows_dict:
        return [], [], target_name
    sorted_r = sorted(rows_dict.keys())
    header_row = rows_dict[sorted_r[0]]
    max_col = max(header_row.keys()) if header_row else 0
    headers = [header_row.get(c, f"col_{c}").strip() for c in range(1, max_col + 1)]
    records: list[dict[str, Any]] = []
    for r_idx in sorted_r[1:]:
        row_cells = rows_dict[r_idx]
        if not any(str(v).strip() for v in row_cells.values()):
            continue
        rec: dict[str, Any] = {"__source_row__": r_idx, "__cell_ref__": f"{target_name}!row:{r_idx}"}
        for c_idx, col_name in enumerate(headers, start=1):
            rec[col_name] = row_cells.get(c_idx, "")
        records.append(rec)
    return headers, records, target_name


def _read_xlsx(path: Path, sheet: str | None) -> tuple[list[str], list[dict[str, Any]], str]:
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        ws_name = sheet if sheet else wb.sheetnames[0]
        if ws_name not in wb.sheetnames:
            raise ValueError(f"Sheet '{ws_name}' not found in {path}; available: {wb.sheetnames}")
        ws = wb[ws_name]
        rows_iter = ws.iter_rows(values_only=True)
        first_row = next(rows_iter, None)
        if first_row is None:
            wb.close()
            return [], [], ws_name
        headers = [str(c).strip() if c is not None else f"col_{i+1}" for i, c in enumerate(first_row)]
        records: list[dict[str, Any]] = []
        for phys_row, row_vals in enumerate(rows_iter, start=2):
            if not any(v is not None and str(v).strip() != "" for v in row_vals):
                continue
            rec: dict[str, Any] = {"__source_row__": phys_row, "__cell_ref__": f"{ws_name}!row:{phys_row}"}
            for idx, col_name in enumerate(headers):
                val = row_vals[idx] if idx < len(row_vals) else None
                rec[col_name] = "" if val is None else val
            records.append(rec)
        wb.close()
        return headers, records, ws_name
    except ImportError:
        return _read_xlsx_stdlib(path, sheet)


def load_table(path_str: str | Path, sheet: str | None = None) -> dict[str, Any]:
    """Load CSV, TSV, JSON (list of dicts), or XLSX preserving physical row numbers."""
    path = Path(path_str)
    if not path.exists():
        raise FileNotFoundError(f"Source data file not found: {path}")

    suffix = path.suffix.lower()
    meta: dict[str, Any] = {
        "file": str(path),
        "file_name": path.name,
        "sha256": file_sha256(path),
        "format": suffix.lstrip("."),
        "sheet": sheet,
        "encoding": "utf-8",
    }

    if suffix in (".csv", ".txt"):
        headers, records, enc = _read_csv_with_fallback(path, ",")
        meta["encoding"] = enc
    elif suffix == ".tsv":
        headers, records, enc = _read_csv_with_fallback(path, "\t")
        meta["encoding"] = enc
    elif suffix == ".xlsx":
        headers, records, ws_name = _read_xlsx(path, sheet)
        meta["sheet"] = ws_name
    elif suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "records" in raw and isinstance(raw["records"], list):
            raw = raw["records"]
        if not isinstance(raw, list):
            raise ValueError(f"JSON table must be a list of objects (or {{'records': [...]}}): {path}")
        headers = []
        seen: set[str] = set()
        for item in raw:
            if isinstance(item, dict):
                for k in item.keys():
                    if k not in seen:
                        seen.add(k)
                        headers.append(str(k))
        records = []
        for idx, item in enumerate(raw, start=1):
            if not isinstance(item, dict):
                continue
            rec: dict[str, Any] = {"__source_row__": idx, "__cell_ref__": f"item:{idx}"}
            for h in headers:
                rec[h] = item.get(h, "")
            records.append(rec)
    else:
        raise ValueError(f"Unsupported table format '{suffix}' for {path}")

    return {"meta": meta, "headers": headers, "records": records}


def inspect_table(path_str: str | Path, sheet: str | None = None) -> dict[str, Any]:
    """Profile columns, numeric ranges, missingness, long labels, and special scientific symbols."""
    loaded = load_table(path_str, sheet=sheet)
    headers: list[str] = loaded["headers"]
    records: list[dict[str, Any]] = loaded["records"]
    meta: dict[str, Any] = loaded["meta"]

    warnings: list[dict[str, Any]] = []
    if len(headers) != len(set(headers)):
        dups = sorted({h for h in headers if headers.count(h) > 1})
        warnings.append({"code": "duplicate_headers", "severity": "warn", "columns": dups})

    col_profiles: dict[str, Any] = {}
    all_special_tokens: set[str] = set()

    for col in headers:
        raw_vals = [rec.get(col, "") for rec in records]
        missing_rows = [rec["__source_row__"] for rec in records if _is_missing(rec.get(col, ""))]
        non_missing = [v for v in raw_vals if not _is_missing(v)]
        nums = [_parse_number(v) for v in non_missing]
        valid_nums = [n for n in nums if n is not None]
        non_numeric_count = len(non_missing) - len(valid_nums)

        if not non_missing:
            col_type = "empty"
        elif non_numeric_count == 0:
            col_type = "numeric"
        elif len(valid_nums) == 0:
            col_type = "categorical"
        else:
            col_type = "mixed"

        profile: dict[str, Any] = {
            "type": col_type,
            "total_rows": len(records),
            "missing_count": len(missing_rows),
            "missing_rows": missing_rows[:20],
            "non_numeric_count": non_numeric_count,
        }

        if valid_nums:
            min_v = min(valid_nums)
            max_v = max(valid_nums)
            pos_vals = [abs(v) for v in valid_nums if abs(v) > 0]
            span_ratio = (max(pos_vals) / min(pos_vals)) if pos_vals else 1.0
            profile.update(
                {
                    "min": min_v,
                    "max": max_v,
                    "median": statistics.median(valid_nums),
                    "order_of_magnitude_span": round(math.log10(span_ratio), 2) if span_ratio > 0 else 0.0,
                }
            )
            if span_ratio >= 1000.0:
                warnings.append(
                    {
                        "code": "extreme_scale_span",
                        "severity": "info",
                        "column": col,
                        "span_ratio": round(span_ratio, 2),
                        "hint": "Consider log scale or split panel if small values are obscured.",
                    }
                )

        str_vals = [str(v).strip() for v in non_missing]
        max_len = max((len(s) for s in str_vals), default=0)
        profile["max_str_len"] = max_len
        profile["unique_count"] = len(set(str_vals))
        profile["sample_values"] = str_vals[:5]

        for text in [col] + str_vals:
            found = GREEK_OR_SCI_RE.findall(text)
            all_special_tokens.update(found)

        if missing_rows:
            warnings.append(
                {
                    "code": "missing_values",
                    "severity": "warn",
                    "column": col,
                    "missing_count": len(missing_rows),
                    "rows": missing_rows[:20],
                    "hint": "Skip NaN honestly when plotting; never impute 0 silently.",
                }
            )
        if col_type == "mixed":
            warnings.append(
                {
                    "code": "mixed_types",
                    "severity": "warn",
                    "column": col,
                    "hint": "Column mixes numeric and non-numeric strings; verify cleaning rules before plotting.",
                }
            )
        if col_type == "categorical" and max_len > 16:
            warnings.append(
                {
                    "code": "long_labels",
                    "severity": "info",
                    "column": col,
                    "max_len": max_len,
                    "hint": "Use horizontal bar chart, text wrapping, or rotated tick labels.",
                }
            )

        col_profiles[col] = profile

    return {
        "meta": meta,
        "row_count": len(records),
        "column_count": len(headers),
        "headers": headers,
        "columns": col_profiles,
        "special_symbols_detected": sorted(all_special_tokens),
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect scientific source data table and emit profile JSON.")
    parser.add_argument("--input", required=True, help="Path to CSV/TSV/XLSX/JSON source table")
    parser.add_argument("--sheet", default=None, help="Optional worksheet name for XLSX")
    parser.add_argument("--out", default=None, help="Optional output JSON path")
    args = parser.parse_args()

    profile = inspect_table(args.input, sheet=args.sheet)
    text = json.dumps(profile, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
