#!/usr/bin/env python3
"""End-to-end synthetic example runner (writes all outputs to caller-supplied --out-dir)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from audit_chart import run_audit
from build_delivery import build_skeleton, finalize_delivery
from chart_engine import render_from_spec
from inspect_data import inspect_table
from probe_env import probe_environment
from trace_svg import query_trace_map


def main() -> int:
    parser = argparse.ArgumentParser(description="Run synthetic example pipeline without polluting Skill dir.")
    parser.add_argument("--out-dir", default=None, help="Output directory (defaults to system temp dir)")
    args = parser.parse_args()

    out_dir = Path(args.out_dir).resolve() if args.out_dir else Path(tempfile.mkdtemp(prefix="chart_demo_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    # Create a temporary synthetic case.json in out_dir (not inside the Skill)
    demo_case = {
        "case_id": "synthetic-demo-001",
        "output_contract": {
            "case_id": "",
            "status": "",
            "summary": "",
            "artifacts": {"svg": "", "pdf": "", "png": "", "trace_map": ""},
            "content_map": {},
            "source_files": {},
            "reproducibility": {},
            "audit": {},
            "edit_history": [],
            "exceptions": [],
        },
    }
    case_path = out_dir / "_synthetic_case.json"
    case_path.write_text(json.dumps(demo_case, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step 1: Probe environment + atomic skeleton
    env_rep = probe_environment(case_path=str(case_path))
    (out_dir / "env_report.json").write_text(json.dumps(env_rep, ensure_ascii=False, indent=2), encoding="utf-8")
    build_skeleton(case_path, out_dir)

    # Step 2: Inspect source table
    data_csv = SKILL_ROOT / "examples" / "sample_data.csv"
    profile = inspect_table(data_csv)
    (out_dir / "data_profile.json").write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step 3 & 4: Render from declarative spec
    spec_path = SKILL_ROOT / "examples" / "sample_chart_spec.json"
    render_res = render_from_spec(spec_path, out_dir, presets_dir=SKILL_ROOT / "presets")

    # Step 5: Run 6-category automated audit + bidirectional lookup check
    audit_res = run_audit(
        svg_path=render_res["svg"],
        trace_map_path=render_res["trace_map"],
        png_path=render_res["png"],
        pdf_path=render_res["pdf"],
        spec_path=spec_path,
        font_report_path=render_res["font_report"],
        layout_report_path=render_res["layout_report"],
        expect_texts=["IL-6", "pg/mL", "μM"],
    )
    audit_path = out_dir / "audit_report.json"
    audit_path.write_text(json.dumps(audit_res, ensure_ascii=False, indent=2), encoding="utf-8")

    # Sample bidirectional query
    q_row = query_trace_map(render_res["trace_map"], source_row=2)
    (out_dir / "sample_bidirectional_query.json").write_text(json.dumps(q_row, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step 6: Contract-safe delivery
    delivery = finalize_delivery(
        case_path=case_path,
        output_dir=out_dir,
        spec_path=spec_path,
        audit_path=audit_path,
        trace_map_path=Path(render_res["trace_map"]),
        notes=["Synthetic example output; NOT an official competition case."],
    )

    print(json.dumps({"out_dir": str(out_dir), "audit_passed": audit_res["passed"], "delivery": delivery}, ensure_ascii=False, indent=2))
    return 0 if audit_res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
