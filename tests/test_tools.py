#!/usr/bin/env python3
"""Unit test suite for 第二题-v1 scripts (data inspection, font coverage, SVG grouping, traceability, 6-category audit, contract preservation)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from audit_chart import _whole_word_unit_present, run_audit
from build_delivery import build_skeleton, finalize_delivery
from chart_engine import render_from_spec
from font_manager import check_glyph_coverage
from inspect_data import inspect_table
from svg_group import group_svg_elements
from trace_svg import query_trace_map, verify_traceability


class TestSkillTools(unittest.TestCase):
    def test_inspect_data_physical_rows_and_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            csv_p = Path(td) / "test.csv"
            csv_p.write_text(
                "group,value,long_desc\n"
                "Ctrl,10.5,Short\n"
                "Treat,NA,Very long experimental description exceeding sixteen chars\n"
                "High,20000,Normal\n",
                encoding="utf-8",
            )
            prof = inspect_table(csv_p)
            self.assertEqual(prof["row_count"], 3)
            self.assertEqual(prof["columns"]["value"]["missing_rows"], [3])  # row 1 header, row 2 Ctrl, row 3 Treat
            codes = {w["code"] for w in prof["warnings"]}
            self.assertIn("missing_values", codes)
            self.assertIn("extreme_scale_span", codes)
            self.assertIn("long_labels", codes)

    def test_font_glyph_coverage_and_superscript_hint(self) -> None:
        cov = check_glyph_coverage(["Weight (g)", "IL-6 μM", "10⁻³"])
        self.assertGreater(cov["checked_unique_chars"], 5)
        # Ensure superscript minus produces either coverage or a clear mathtext hint
        if not cov["passed"]:
            self.assertTrue(any("mathtext" in h for h in cov["hints"]))

    def test_whole_word_unit_matching(self) -> None:
        self.assertFalse(_whole_word_unit_present("g", "Cell Growth Rate"))
        self.assertTrue(_whole_word_unit_present("g", "Body Weight (g)"))
        self.assertTrue(_whole_word_unit_present("pg/mL", "IL-6 (pg/mL)"))

    def test_render_trace_audit_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            spec_p = SKILL_ROOT / "examples" / "sample_chart_spec.json"
            render_res = render_from_spec(spec_p, td_p, presets_dir=SKILL_ROOT / "presets")

            audit_res = run_audit(
                svg_path=render_res["svg"],
                trace_map_path=render_res["trace_map"],
                png_path=render_res["png"],
                pdf_path=render_res["pdf"],
                spec_path=spec_p,
                font_report_path=render_res["font_report"],
                layout_report_path=render_res["layout_report"],
                expect_texts=["IL-6", "pg/mL", "μM"],
            )
            self.assertTrue(audit_res["passed"], f"Audit failed: {json.dumps(audit_res, ensure_ascii=False)}")

            # Bidirectional query
            q_row = query_trace_map(render_res["trace_map"], source_row=2)
            self.assertTrue(len(q_row["elements"]) >= 1)
            gid = q_row["elements"][0]["elements"][0]
            q_id = query_trace_map(render_res["trace_map"], element_id=gid)
            self.assertEqual(q_id["source"]["row"], 2)

            # Tamper detection: corrupt a value in trace_map and verify trace_svg catches it
            tm_data = json.loads(Path(render_res["trace_map"]).read_text(encoding="utf-8"))
            tm_data["content_map"]["values"][0]["value"] = 99999.0
            tampered_tm = td_p / "tampered_trace.json"
            tampered_tm.write_text(json.dumps(tm_data, ensure_ascii=False), encoding="utf-8")
            ver = verify_traceability(render_res["svg"], tampered_tm)
            self.assertFalse(ver["passed"])
            self.assertEqual(len(ver["value_mismatches"]), 1)

    def test_svg_group_standalone(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            svg_p = Path(td) / "mini.svg"
            svg_p.write_text(
                '<?xml version="1.0" encoding="utf-8"?>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
                '<rect id="bar-a-1" x="10" y="10" width="10" height="50"/>'
                '<rect id="bar-a-2" x="30" y="20" width="10" height="40"/>'
                "</svg>",
                encoding="utf-8",
            )
            res = group_svg_elements(svg_p, [{"group_id": "series-a", "match_prefix": "bar-a-"}])
            self.assertEqual(res["groups"][0]["status"], "grouped")
            self.assertEqual(res["groups"][0]["wrapped_count"], 2)

    def test_build_delivery_preserves_all_contract_keys(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            case_p = td_p / "case.json"
            case_p.write_text(
                json.dumps(
                    {
                        "case_id": "zzu-case-99",
                        "output_contract": {
                            "case_id": "",
                            "status": "",
                            "custom_required_field": "",
                            "artifacts": {"svg": "", "png": ""},
                            "exceptions": [],
                        },
                    }
                ),
                encoding="utf-8",
            )
            out_d = td_p / "out"
            build_skeleton(case_p, out_d)
            audit_p = td_p / "audit.json"
            audit_p.write_text(json.dumps({"passed": True, "categories": {}}), encoding="utf-8")
            finalize_delivery(case_p, out_d, audit_path=audit_p)
            result = json.loads((out_d / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["case_id"], "zzu-case-99")
            self.assertIn("custom_required_field", result)
            self.assertEqual(result["status"], "completed")


if __name__ == "__main__":
    unittest.main()
