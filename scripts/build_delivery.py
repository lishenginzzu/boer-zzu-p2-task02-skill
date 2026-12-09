#!/usr/bin/env python3
"""Atomic, contract-safe result.json and provenance.json builder for Harbor submissions."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp.{os.getpid()}")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(text, encoding="utf-8")
    # Re-parse before swapping so a truncated/invalid JSON never overwrites target
    json.loads(tmp.read_text(encoding="utf-8"))
    os.replace(tmp, target)


def _default_for_contract_value(val: Any) -> Any:
    if isinstance(val, dict):
        return {k: _default_for_contract_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return []
    if isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return 0
    return ""


def build_skeleton(case_path: Path | None, output_dir: Path) -> Path:
    """Create initial result.json skeleton preserving every output_contract key and case_id."""
    payload: dict[str, Any] = {}
    if case_path and case_path.exists():
        case_data = json.loads(case_path.read_text(encoding="utf-8"))
        contract = case_data.get("output_contract")
        if isinstance(contract, dict):
            payload = _default_for_contract_value(contract)
        if "case_id" in case_data:
            payload["case_id"] = case_data["case_id"]

    payload.setdefault("status", "in_progress")
    payload.setdefault("exceptions", [])
    out_file = output_dir / "result.json"
    _atomic_write_json(out_file, payload)
    return out_file


def _populate_contract_fields(
    payload: dict[str, Any],
    artifacts: dict[str, str],
    trace_map: dict[str, Any],
    audit: dict[str, Any],
    edits: list[dict[str, Any]],
    notes: list[str],
) -> None:
    """Populate known contract keys conservatively without deleting or renaming existing keys."""
    status_val = "completed" if audit.get("passed") else "partial"
    if "status" in payload:
        payload["status"] = status_val
    if "summary" in payload and not payload["summary"]:
        payload["summary"] = (
            f"Generated {len(trace_map.get('content_map', {}).get('values', []))} traceable chart values; "
            f"6-category audit passed={audit.get('passed')}."
        )
    if "artifacts" in payload and isinstance(payload["artifacts"], dict):
        for k in list(payload["artifacts"].keys()):
            if k in artifacts:
                payload["artifacts"][k] = artifacts[k]
    if "outputs" in payload and isinstance(payload["outputs"], dict):
        for k in list(payload["outputs"].keys()):
            if k in artifacts:
                payload["outputs"][k] = artifacts[k]
    if "content_map" in payload:
        payload["content_map"] = trace_map.get("content_map", {})
    if "source_files" in payload:
        payload["source_files"] = trace_map.get("source_files", {})
    if "reproducibility" in payload and isinstance(payload["reproducibility"], dict):
        payload["reproducibility"].update(
            {
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "source_files": trace_map.get("source_files", {}),
                "reproduce_script": artifacts.get("reproduce_script", ""),
            }
        )
    if "audit" in payload:
        payload["audit"] = audit
    if "edit_history" in payload and isinstance(payload["edit_history"], list):
        payload["edit_history"] = edits
    if "exceptions" in payload and isinstance(payload["exceptions"], list):
        exc_list = list(notes)
        for cat_name, cat_res in audit.get("categories", {}).items():
            for iss in cat_res.get("issues", []):
                exc_list.append(f"[{cat_name}] {iss}")
        payload["exceptions"] = exc_list


def finalize_delivery(
    case_path: Path | None,
    output_dir: Path,
    spec_path: Path | None = None,
    audit_path: Path | None = None,
    trace_map_path: Path | None = None,
    edits_path: Path | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    """Finalize result.json (preserving all original contract keys) and write provenance.json."""
    result_file = output_dir / "result.json"
    if not result_file.exists():
        build_skeleton(case_path, output_dir)

    payload = json.loads(result_file.read_text(encoding="utf-8"))
    if case_path and case_path.exists():
        case_data = json.loads(case_path.read_text(encoding="utf-8"))
        if "case_id" in case_data:
            payload["case_id"] = case_data["case_id"]
        contract = case_data.get("output_contract")
        if isinstance(contract, dict):
            for k, v in contract.items():
                if k not in payload:
                    payload[k] = _default_for_contract_value(v)

    trace_map = json.loads(trace_map_path.read_text(encoding="utf-8")) if trace_map_path and trace_map_path.exists() else {}
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path and audit_path.exists() else {}
    spec = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path and spec_path.exists() else {}
    edits = json.loads(edits_path.read_text(encoding="utf-8")) if edits_path and edits_path.exists() else []

    stem = spec.get("output_stem", trace_map.get("output_stem", "figure"))
    artifacts = {
        "svg": str(output_dir / f"{stem}.svg"),
        "pdf": str(output_dir / f"{stem}.pdf"),
        "png": str(output_dir / f"{stem}.png"),
        "trace_map": str(trace_map_path) if trace_map_path else "",
        "audit_report": str(audit_path) if audit_path else "",
        "reproduce_script": str(output_dir / f"{stem}_reproduce.py"),
    }

    _populate_contract_fields(payload, artifacts, trace_map, audit, edits, notes or [])
    _atomic_write_json(result_file, payload)

    provenance = {
        "schema_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "case_id": payload.get("case_id"),
        "source_files": trace_map.get("source_files", {}),
        "chart_spec": spec,
        "artifacts": artifacts,
        "audit_summary": {
            "passed": audit.get("passed"),
            "categories": {k: v.get("status") for k, v in audit.get("categories", {}).items()},
        },
        "edit_history": edits,
        "uncertainties_and_limitations": list(notes or []),
    }
    prov_file = output_dir / "provenance.json"
    _atomic_write_json(prov_file, provenance)

    return {"result_json": str(result_file), "provenance_json": str(prov_file), "status": payload.get("status")}


def main() -> int:
    parser = argparse.ArgumentParser(description="Build atomic, contract-safe result.json and provenance.json.")
    parser.add_argument("--mode", choices=["skeleton", "finalize"], required=True)
    parser.add_argument("--case", default=None, help="Path to /input/case.json")
    parser.add_argument("--output-dir", required=True, help="Output directory (e.g. /app/output)")
    parser.add_argument("--spec", default=None, help="Path to chart_spec.json")
    parser.add_argument("--audit", default=None, help="Path to audit_report.json")
    parser.add_argument("--trace-map", default=None, help="Path to *_trace_map.json")
    parser.add_argument("--edits", default=None, help="Optional JSON list of edit_history records")
    parser.add_argument("--note", action="append", default=[], help="Uncertainty or limitation note (repeatable)")
    args = parser.parse_args()

    case_p = Path(args.case) if args.case else None
    out_d = Path(args.output_dir)

    if args.mode == "skeleton":
        res = build_skeleton(case_p, out_d)
        print(json.dumps({"result_json": str(res), "mode": "skeleton"}, ensure_ascii=False, indent=2))
        return 0

    res = finalize_delivery(
        case_path=case_p,
        output_dir=out_d,
        spec_path=Path(args.spec) if args.spec else None,
        audit_path=Path(args.audit) if args.audit else None,
        trace_map_path=Path(args.trace_map) if args.trace_map else None,
        edits_path=Path(args.edits) if args.edits else None,
        notes=args.note,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
